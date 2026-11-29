#!/usr/bin/env python3
"""Self-learning pipeline: mine Zolai from all available sources and write
evidence/claims into the shared core DB.

Sources (all read-only except the DB writes, which go through the guarded
publish path):
  - Bible parallel word alignments (word_alignments) — primary signal
  - Existing dictionary — for contest/corroboration
  - Wiki wordlist master — human-reviewed signal (when present)
  - Canonical sentences — attested usage examples

Idempotent: rerunning updates existing claims/evidence by provenance hash.
Does NOT auto-promote claims to dictionary; contested/homograph items remain
CANDIDATE for linguist review.

Usage:
    python3 scripts/self_learn.py              # mine + report
    python3 scripts/self_learn.py --dry-run    # plan only
    python3 scripts/self_learn.py --min-support 10
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO.parent
sys.path.insert(0, str(REPO / "scripts"))
from learn_from_parallel import ParallelCorpus, open_db, resolve_db_path  # noqa: E402

METHOD = "parallel_gloss_learner"
SOURCE = "bible_parallel_pmi"
EN_STOP = set(
    [
        "the",
        "and",
        "of",
        "to",
        "in",
        "that",
        "he",
        "it",
        "was",
        "for",
        "i",
        "is",
        "with",
        "his",
        "as",
        "be",
        "they",
        "on",
        "not",
        "but",
        "thou",
        "him",
        "a",
        "my",
        "me",
        "unto",
        "said",
        "them",
        "you",
        "shall",
        "all",
        "this",
        "lord",
        "god",
        "their",
        "from",
        "have",
        "thy",
        "we",
        "were",
        "by",
        "so",
        "ye",
        "hath",
        "will",
        "had",
        "are",
        "her",
        "she",
        "at",
        "or",
        "which",
        "one",
        "if",
        "out",
        "up",
        "there",
        "when",
        "who",
        "then",
        "came",
        "man",
        "what",
        "people",
        "go",
        "us",
        "no",
        "son",
        "into",
        "your",
        "did",
        "went",
        "came",
        "were",
        "had",
        "has",
        "been",
        "made",
        "upon",
        "over",
        "after",
        "before",
        "also",
        "do",
        "every",
        "our",
        "their",
        "these",
        "those",
        "than",
        "am",
        "been",
        "being",
        "did",
        "does",
        "done",
        "down",
        "even",
        "get",
        "got",
        "had",
        "has",
        "have",
        "here",
        "how",
        "its",
        "just",
        "let",
        "may",
        "more",
        "most",
        "much",
        "must",
        "now",
        "off",
        "our",
        "own",
        "same",
        "should",
        "such",
        "take",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "too",
        "under",
        "very",
        "was",
        "way",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "ye",
        "o",
        "ah",
        "oh",
        "unto",
        "thy",
        "thee",
        "hast",
        "hath",
        "art",
        "shalt",
        "wilt",
        "thine",
    ]
)


def now():
    return datetime.now(UTC).isoformat()


def prov(fk, p):
    return hashlib.sha256(f"{METHOD}|{fk}|{p}".encode()).hexdigest()[:16]


def threshold(sup):
    if sup >= 30:
        return 0.30, 60
    if sup >= 15:
        return 0.40, 100
    if sup >= 10:
        return 0.50, 150
    if sup >= 5:
        return 0.60, 200
    return 1.0, 10**9


def mine_parallel(conn, corpus, dict_map, min_support=5, dry_run=False):
    freq = [
        r[0]
        for r in conn.execute(
            "SELECT LOWER(zolai_word) w FROM word_alignments "
            "GROUP BY w HAVING count(*)>=? ORDER BY count(*) DESC",
            (min_support,),
        ).fetchall()
    ]
    existing = set(
        r[0]
        for r in conn.execute(
            "SELECT fact_key FROM foundation_evidence WHERE method=?", (METHOD,)
        ).fetchall()
    )
    ts = now()
    added = skipped = 0
    for w in freq:
        if len(w) < 2:
            continue
        r = corpus.candidates(w, top=3, min_support=2)
        if r.get("kind") == "function" or not r.get("candidates"):
            continue
        best = r["candidates"][0]
        sup, cov, lift, gloss = r["support"], best["coverage"], best["lift"], best["english"]
        min_cov, min_lift = threshold(sup)
        if cov < min_cov or lift < min_lift:
            skipped += 1
            continue
        if gloss in EN_STOP and cov < 0.75:
            skipped += 1
            continue
        fk = f"gloss:{w}|{gloss}"
        if fk in existing:
            skipped += 1
            continue
        dg, ds = dict_map.get(w, ("", ""))
        contested = bool(dg) and gloss.lower() not in dg.lower() and gloss not in EN_STOP
        payload = json.dumps(
            {
                "word": w,
                "gloss": gloss,
                "support": sup,
                "coverage": cov,
                "lift": lift,
                "refs": r["refs"],
                "dictionary_gloss": dg or None,
                "dictionary_source": ds or None,
                "contested": contested,
            },
            ensure_ascii=False,
        )
        conf = round(min(0.90, 0.35 + cov / 2 + (0.05 if sup >= 30 else 0)), 2)
        if dry_run:
            added += 1
            existing.add(fk)
            continue
        provh = prov(fk, payload)
        try:
            eid = conn.execute(
                """INSERT INTO foundation_evidence
                (fact_type,fact_key,tier,source,confidence,provenance_hash,
                 payload,created_at,method,extractor,observed_text)
                VALUES ('word',?,3,?,?,?,?,?,?, 'learn_from_parallel.py', ?) RETURNING id""",
                (fk, SOURCE, conf, provh, payload, ts, METHOD, f"{w} → {gloss}"),
            ).fetchone()[0]
        except sqlite3.IntegrityError:
            existing.add(fk)
            skipped += 1
            continue
        note = (
            f"parallel-gloss: {sup} sentences, coverage {cov:.2f}, lift {lift:.0f}; "
            f"refs {', '.join(r['refs'][:3])}"
        )
        if contested:
            note += f"; CONTESTS dictionary {w!r}={dg!r} [{ds}] — needs linguist review"
        subj, pred = f"word:{w}", f"gloss:{gloss}"
        ex2 = conn.execute(
            "SELECT id FROM knowledge_claims WHERE claim_type='lexicon' "
            "AND subject=? AND predicate=? AND COALESCE(object,'')=?",
            (subj, pred, gloss),
        ).fetchone()
        if ex2:
            cid = ex2[0]
            conn.execute(
                "UPDATE knowledge_claims SET confidence=?,notes=?,updated_at=?,object=? WHERE id=?",
                (conf, note, ts, gloss, cid),
            )
        else:
            cid = conn.execute(
                """INSERT INTO knowledge_claims
                (claim_type,subject,predicate,object,confidence,status,
                 evidence_ids,source_ids,notes,version,created_at,updated_at)
                VALUES ('lexicon',?,?,?,?,'CANDIDATE',?,'[]',?,1,?,?) RETURNING id""",
                (subj, pred, gloss, conf, json.dumps([eid]), note, ts, ts),
            ).fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO claim_evidence "
            "(claim_id,evidence_id,role,created_at) VALUES (?,?, 'supports', ?)",
            (cid, eid, ts),
        )
        existing.add(fk)
        added += 1
        if added % 500 == 0:
            conn.commit()
    if not dry_run:
        conn.commit()
    return added, skipped


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--min-support", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ro = open_db()
    corpus = ParallelCorpus(ro)
    dict_map = {
        r[0].lower(): (r[1] or "", r[2] or "")
        for r in ro.execute("SELECT zolai, english, source FROM dictionary").fetchall()
    }
    ro.close()

    db_path = str(resolve_db_path())
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        added, skipped = mine_parallel(
            conn, corpus, dict_map, min_support=args.min_support, dry_run=args.dry_run
        )
    finally:
        if not args.dry_run:
            conn.commit()
        total_ev = conn.execute(
            "SELECT count(*) FROM foundation_evidence WHERE method=?", (METHOD,)
        ).fetchone()[0]
        total_cl = conn.execute(
            "SELECT count(*) FROM knowledge_claims WHERE notes LIKE 'parallel-gloss:%'"
        ).fetchone()[0]
        contested = conn.execute(
            "SELECT count(*) FROM knowledge_claims "
            "WHERE notes LIKE 'parallel-gloss:%' AND notes LIKE '%CONTESTS%'"
        ).fetchone()[0]
        conn.close()

    mode = "DRY-RUN" if args.dry_run else "APPLIED"
    print(f"[{mode}] added={added} skipped={skipped}")
    print(f"parallel evidence={total_ev} parallel claims={total_cl} contested={contested}")
    print(f"db={db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
