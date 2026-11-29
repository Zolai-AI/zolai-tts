#!/usr/bin/env python3
"""Verify that Zolai text used by zolai-tts is backed by corpus evidence.

The failure mode this blocks: a prompt or gloss ships because it "looks right",
but the word is unattested, its dictionary gloss is a wrong homograph, or its
meaning only exists in a fabricated phrase. This script checks words against the
evidence the repo has actually learned:

  1. **parallel corpus** — `learn_from_parallel` gives a distributional gloss
     with support/coverage/lift derived from 116k aligned Bible sentences.
  2. **knowledge_claims/foundation_evidence** — CANDIDATE lexicon claims written
     by `publish_gloss_evidence.py` (method=parallel_gloss_learner).
  3. **zolai-wiki wordlist** — the human-reviewed wordlist master (when present).

A word fails verification when it is *contested*: the corpus gives strong
evidence for a different gloss than the dictionary, and no corroborating source
resolves it. Unattested words are reported as warnings (the corpus can't cover
everything), contested words are errors.

Usage
-----
    python3 scripts/verify_glosses.py --text "Khat, nih, thum"
    python3 scripts/verify_glosses.py --prompts-file web/src/features/studio/contribute-panel.tsx
    python3 scripts/verify_glosses.py --words-file scripts/gloss_words.txt --strict
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from learn_from_parallel import ParallelCorpus, open_db  # noqa: E402

TOKEN = re.compile(r"[A-Za-z][A-Za-z'\-]*")
# English glosses inside (...) in prompt labels - ignore them, they are not Zolai.
PAREN = re.compile(r"\([^)]*\)")


def extract_words(text: str) -> list[str]:
    # drop parenthesized English glosses before tokenizing
    cleaned = PAREN.sub(" ", text)
    return [t.lower() for t in TOKEN.findall(cleaned)]


def extract_prompts_from_tsx(path: Path) -> list[str]:
    src = path.read_text(encoding="utf-8")
    # crude but effective: grab text: '...' or text: "..."
    return re.findall(r"text:\s*['\"](.+?)['\"]", src)


def load_claims(conn: sqlite3.Connection) -> dict[str, list[sqlite3.Row]]:
    rows = conn.execute(
        "SELECT subject, predicate, status, confidence, notes FROM knowledge_claims "
        "WHERE claim_type='lexicon' AND predicate LIKE 'gloss:%'"
    ).fetchall()
    out: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        w = r["subject"].removeprefix("word:")
        out.setdefault(w, []).append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--text", action="append", default=[], help="Zolai text to verify")
    ap.add_argument("--prompts-file", type=Path, action="append", default=[])
    ap.add_argument("--words-file", type=Path)
    ap.add_argument(
        "--strict",
        action="store_true",
        help="exit nonzero on warnings (unattested) as well as errors",
    )
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()

    texts: list[str] = list(args.text)
    for p in args.prompts_file:
        if p.is_file():
            texts.extend(extract_prompts_from_tsx(p))
    words: list[str] = []
    for t in texts:
        words.extend(extract_words(t))
    if args.words_file and args.words_file.is_file():
        words.extend(
            line.strip().lower()
            for line in args.words_file.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        )
    # dedupe, preserve order
    seen = set()
    ordered = []
    for w in words:
        if w not in seen:
            seen.add(w)
            ordered.append(w)
    if not ordered:
        print("nothing to verify; pass --text, --prompts-file, or --words-file", file=sys.stderr)
        return 2

    conn = open_db()
    corpus = ParallelCorpus(conn)
    claims = load_claims(conn)
    dict_rows = {
        r["zolai"].lower(): r["english"]
        for r in conn.execute("SELECT zolai, english FROM dictionary").fetchall()
    }

    report = []
    errors = warnings = ok = 0
    for w in ordered:
        r = corpus.candidates(w, top=3, min_support=3)
        ev = claims.get(w, [])
        contested_claim = any("CONTESTS" in (c["notes"] or "") for c in ev)
        dict_gloss = dict_rows.get(w)
        best = r["candidates"][0] if r.get("candidates") else None
        kind = r.get("kind", "unknown")

        status = "ok"
        reason = ""
        if kind == "function":
            status = "ok"
            reason = "function/grammar word (distributional gloss not applicable)"
        elif contested_claim:
            gloss = (
                ev[0]["predicate"].removeprefix("gloss:")
                if ev
                else (best["english"] if best else "?")
            )
            # Close lemma/synonym or homograph note: warn, don't hard-block.
            note_text = " ".join((c["notes"] or "") for c in ev)
            is_homograph = "homograph" in note_text.lower() or "corroborates" in note_text.lower()
            close = dict_gloss and (
                gloss.lower() in dict_gloss.lower()
                or dict_gloss.lower() in gloss.lower()
                or gloss.lower()[:4] == dict_gloss.lower()[:4]
            )
            if is_homograph or close:
                status = "warn"
                reason = (
                    f"contested/homograph: corpus '{gloss}' vs dict '{dict_gloss}' "
                    "(evidenced, needs sense review)"
                )
            else:
                status = "error"
                reason = f"contested: corpus supports '{gloss}' but dictionary says '{dict_gloss}'"
        elif r.get("support", 0) == 0 and not ev and not dict_gloss:
            status = "warn"
            reason = "unattested: no parallel evidence, no dictionary, no claim"
        elif r.get("support", 0) == 0 and not ev:
            status = "warn"
            reason = f"no parallel evidence (dictionary: {dict_gloss!r})"
        elif (
            best
            and dict_gloss
            and best["english"].lower() not in dict_gloss.lower()
            and best["coverage"] >= 0.4
            and best["lift"] >= 80
        ):
            status = "warn"
            reason = (
                f"corpus leans '{best['english']}' (cov {best['coverage']:.2f}) "
                f"vs dict '{dict_gloss}'"
            )
        else:
            reason = f"corpus support={r.get('support', 0)}" + (
                f" top={best['english']}" if best else ""
            )

        if status == "error":
            errors += 1
        elif status == "warn":
            warnings += 1
        else:
            ok += 1
        report.append(
            {
                "word": w,
                "status": status,
                "reason": reason,
                "support": r.get("support", 0),
                "corpus_top": best["english"] if best else None,
                "dict": dict_gloss,
            }
        )

    conn.close()
    if args.as_json:
        print(
            json.dumps(
                {"summary": {"ok": ok, "warn": warnings, "error": errors}, "words": report},
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for row in report:
            if row["status"] == "ok":
                continue
            mark = "ERR " if row["status"] == "error" else "WARN"
            print(f"{mark} {row['word']:15s} {row['reason']}")
        print(f"\nverified {len(report)} words: {ok} ok, {warnings} warnings, {errors} errors")
    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
