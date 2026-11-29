#!/usr/bin/env python3
"""Learn Zolai glosses from the Bible parallel corpus, without the dictionary.

Why
---
``word_alignments`` agrees with ``dictionary.english`` for 61% of its rows, so it
is partly a re-export of the dictionary's single-sense bias rather than evidence
from the translation itself. That is the wrong thing to trust when the task is to
correct the dictionary: ``sawm`` aligns to "try to" 275/275 times even though the
wordlist and the compounds (``sawm leh li`` = 14) attest it as ten.

Method (distributional, corpus-only)
-----------------------------------
1. Take aligned sentence pairs from ``bible_verses`` (``zo_tedim2010`` /
   ``zo_tdb77`` ↔ ``en_kJV``) and ``corpus_parallel_pairs``.
2. Tokenize both sides.
3. Build the baseline English unigram distribution over the whole corpus.
4. For each Zolai token, take the English tokens appearing in its aligned
   sentences and score them by **lift** (P(en | zo) / P(en)), with a minimum
   support count. A word's gloss is what reliably co-occurs with it *more* than
   chance, across many independent verses.
5. Report candidates with counts and verse refs so a human (or the DB write-back)
   can see the evidence, never just a bare assertion.

This yields evidence, not truth: a high-lift candidate that contradicts the
wordlist is flagged as a homograph needing sense selection rather than silently
overriding either source.

Usage
-----
    python3 scripts/learn_from_parallel.py --word li --word sawm
    python3 scripts/learn_from_parallel.py --words scripts/gloss_words.txt --json
    python3 scripts/learn_from_parallel.py --all --min-support 20 --top 4
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent

_TOKEN = re.compile(r"[A-Za-z][A-Za-z'\-]*|\d+")


def resolve_db_path() -> Path:
    direct = os.environ.get("ZOLAI_DB_PATH", "").strip()
    if direct:
        return Path(direct).expanduser()
    root = os.environ.get("ZOLAI_DATA_ROOT", "").strip()
    if root:
        return Path(root).expanduser() / "zolai.db"
    return WORKSPACE_ROOT / "data" / "zolai.db"


def open_db() -> sqlite3.Connection:
    path = resolve_db_path()
    if not path.exists():
        raise SystemExit(f"core database not found: {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def tokenize_zo(text: str) -> list[str]:
    """Zolai side: keep hyphenated compounds whole (``pa-khoi`` is one word)."""
    return [t.lower() for t in _TOKEN.findall(text or "")]


def tokenize_en(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text or "")]


class ParallelCorpus:
    """Aligned (zolai_tokens, english_tokens, ref) pairs from every parallel table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.pairs: list[tuple[list[str], list[str], str]] = []
        self.en_total = 0
        self.en_freq: Counter[str] = Counter()
        self._load(conn)

    def _add(self, zo: str, en: str, ref: str) -> None:
        zt, et = tokenize_zo(zo), tokenize_en(en)
        if not zt or not et:
            return
        self.pairs.append((zt, et, ref))
        self.en_freq.update(et)
        self.en_total += len(et)

    def _load(self, conn: sqlite3.Connection) -> None:
        tables = [
            ("bible_verses", "zo_tedim2010", "en_kJV", "ref"),
            ("bible_verses", "zo_tdb77", "en_kJV", "ref"),
            ("corpus_parallel_pairs", "source", "target", "ref"),
        ]
        for table, zo_col, en_col, ref_col in tables:
            try:
                rows = conn.execute(
                    f"SELECT {zo_col} AS zo, {en_col} AS en, {ref_col} AS ref "
                    f"FROM {table} WHERE {zo_col} IS NOT NULL AND {en_col} IS NOT NULL"
                ).fetchall()
            except sqlite3.Error:
                continue
            for r in rows:
                self._add(r["zo"], r["en"], r["ref"] or "")
        # canonical_sentences carries its own aligned translation column
        try:
            for r in conn.execute(
                "SELECT text, translation, id FROM canonical_sentences "
                "WHERE translation IS NOT NULL AND translation != ''"
            ).fetchall():
                self._add(r["text"], r["translation"], f"cs:{r['id']}")
        except sqlite3.Error:
            pass

    def candidates(self, word: str, *, top: int = 6, min_support: int = 3) -> dict[str, Any]:
        """English tokens that co-occur with ``word`` far above corpus baseline."""
        w = word.lower()
        contexts: list[tuple[list[str], str]] = []
        zo_counts: Counter[str] = Counter()
        for zt, et, ref in self.pairs:
            if w in zt:
                contexts.append((et, ref))
                zo_counts.update(zt)
        n_ctx = len(contexts)
        if n_ctx == 0:
            return {"word": word, "support": 0, "candidates": [], "refs": []}

        co: Counter[str] = Counter()
        for et, _ in contexts:
            co.update(set(et))  # one credit per sentence, not per repeat

        out = []
        for en, cnt in co.most_common(200):
            if cnt < min_support:
                continue
            p_given = cnt / n_ctx
            p_base = max(self.en_freq[en], 1) / max(self.en_total, 1)
            lift = p_given / p_base
            # Stop the obvious: English function words dominate every context.
            if p_base > 0.05 and lift < 4:
                continue
            out.append(
                {
                    "english": en,
                    "sentences": cnt,
                    "coverage": round(p_given, 3),
                    "baseline": round(p_base, 5),
                    "lift": round(lift, 1),
                }
            )
        out.sort(key=lambda d: (-(d["coverage"] * min(d["lift"], 400)), -d["sentences"]))
        # A word in most sentences whose best candidate covers only a few of them
        # is a function word (``hi`` sits in 86% of Zolai verses). Ranking it by
        # lift produces noise, so it is classified rather than glossed.
        share = n_ctx / max(len(self.pairs), 1)
        kind = "content"
        # Two failure modes both mean "this word has no distributional gloss":
        #   * it is rare in context but ubiquitous in the corpus (``hi`` is in
        #     86% of verses, so every English token "co-occurs" with it and its
        #     best candidate is simply the most common word in the corpus);
        #   * no candidate clears a meaningful lift at all.
        # In both cases the answer is grammar (copula, particle, article), which
        # distribution cannot supply, so it is labelled rather than guessed.
        best_lift = out[0]["lift"] if out else 0.0
        best_cov = out[0]["coverage"] if out else 0.0
        if share > 0.5 or best_lift < 20 or (share > 0.25 and best_cov < 0.15):
            kind = "function"
        return {
            "word": word,
            "support": n_ctx,
            "sentence_share": round(share, 3),
            "kind": kind,
            "total_zolai_tokens": len(zo_counts),
            "candidates": out[:top],
            "refs": [ref for _, ref in contexts[:5]],
        }


def cross_check(conn: sqlite3.Connection, word: str, learned: list[str]) -> dict[str, Any]:
    """Compare the corpus result with the dictionary and the wiki wordlist."""
    d = conn.execute(
        "SELECT english, source FROM dictionary WHERE LOWER(zolai)=LOWER(?) LIMIT 1", (word,)
    ).fetchone()
    rev = conn.execute(
        "SELECT translations FROM dictionary_en_zo WHERE LOWER(headword)=LOWER(?) LIMIT 1",
        (learned[0] if learned else "",),
    ).fetchone()
    return {
        "dictionary_gloss": (d["english"] if d else None),
        "dictionary_source": (d["source"] if d else None),
        "reverse_index_agrees": bool(rev and word.lower() in (rev["translations"] or "").lower()),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--word", action="append", default=[], help="word to learn (repeatable)")
    ap.add_argument("--words", type=Path, help="file of words, one per line")
    ap.add_argument(
        "--all", action="store_true", help="learn every studio word in scripts/gloss_words.txt"
    )
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--min-support", type=int, default=3)
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()

    words = list(args.word)
    for path in (args.words, WORKSPACE_ROOT / "zolai-tts" / "scripts" / "gloss_words.txt"):
        if path and path.is_file():
            words += [
                line.strip()
                for line in path.read_text().splitlines()
                if line.strip() and not line.startswith("#")
            ]
    if args.all:
        words = words or [
            line.strip()
            for line in (REPO_ROOT / "scripts" / "gloss_words.txt").read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]
    words = list(dict.fromkeys(w.lower() for w in words))
    if not words:
        print("no words given; use --word/--words/--all", file=sys.stderr)
        return 2

    conn = open_db()
    corpus = ParallelCorpus(conn)
    print(
        f"parallel corpus: {len(corpus.pairs):,} aligned pairs, "
        f"{corpus.en_total:,} English tokens\n",
        file=sys.stderr,
    )

    results = []
    for w in words:
        r = corpus.candidates(w, top=args.top, min_support=args.min_support)
        r.update(cross_check(conn, w, [c["english"] for c in r["candidates"]]))
        results.append(r)

    conn.close()

    if args.as_json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0

    for r in results:
        tag = (
            " [FUNCTION WORD — gloss from grammar, not distribution]"
            if r.get("kind") == "function"
            else ""
        )
        print(
            f"\n{r['word']}  (appears in {r['support']} aligned sentences, "
            f"{r.get('sentence_share', 0):.0%} of corpus){tag}"
        )
        if not r["candidates"]:
            print("   NO corpus evidence → unverified")
            continue
        for c in r["candidates"]:
            print(
                f"   {c['english']:22s} lift={c['lift']:8.1f}  "
                f"sent={c['sentences']:5d}  cov={c['coverage']:.2f}"
            )
        disagrees = bool(
            r["dictionary_gloss"]
            and r["candidates"]
            and not any(
                c["english"] in (r["dictionary_gloss"] or "").lower() for c in r["candidates"][:2]
            )
        )
        marker = "  ← CORPUS DISAGREES (homograph / wrong sense)" if disagrees else ""
        print(
            f"   dictionary says: {r['dictionary_gloss']!r} "
            f"[{r['dictionary_source'] or '—'}]"
            f"{marker}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
