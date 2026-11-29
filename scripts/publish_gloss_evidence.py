#!/usr/bin/env python3
"""Write corpus-derived gloss evidence into the core DB as reviewable claims.

What this does — and deliberately does not do
---------------------------------------------
``dictionary`` is owned by zolai-core and read by the whole platform, so this
script never rewrites it. Instead it records what the Bible parallel actually
shows, into the tables already designed for exactly that:

* ``foundation_evidence`` — one row per (word, gloss) with the measured
  lift/coverage/support and verse refs (``method='parallel_gloss_learner'``,
  a new method so it cannot collide with the 78,454 existing ``bible_parallel``
  rows). Unique on ``(fact_type, fact_key, source, method)`` → idempotent.
* ``knowledge_claims`` — ``claim_type='lexicon'``, ``subject='word:X'``,
  ``predicate='gloss:Y'``, guarded by ``ux_kc_claim_key`` → idempotent.
* ``claim_evidence`` — the links, because ``SUPPORTED``/``VERIFIED`` require
  them (zolai/knowledge/promotion.py contract).

Claims are written as **CANDIDATE**, never SUPPORTED: promotion is the review
pipeline's decision, and a distributional measurement is not a linguist's
approval. Where the corpus contradicts the dictionary the note says so explicitly
so the reviewer sees the conflict instead of a silent "correction".

Status policy
-------------
    corpus agrees with dictionary + wordlist   → CANDIDATE (corroborated)
    corpus contradicts dictionary              → CANDIDATE (contested: …)
    word absent from the parallel corpus       → nothing written (unverified)

Usage
-----
    python3 scripts/publish_gloss_evidence.py                 # dry run (default)
    python3 scripts/publish_gloss_evidence.py --apply         # write
    python3 scripts/publish_gloss_evidence.py --apply --json
    python3 scripts/publish_gloss_evidence.py --revert        # undo our rows
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from learn_from_parallel import ParallelCorpus, open_db, resolve_db_path  # noqa: E402

METHOD = "parallel_gloss_learner"
SOURCE = "bible_parallel_pmi"
LEDGER = WORKSPACE_ROOT / "data" / "backups" / "gloss_evidence_ledger.jsonl"

# Minimum evidence to bother a reviewer with.
MIN_SUPPORT = 20
MIN_COVERAGE = 0.30
MIN_LIFT = 40.0


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _prov_hash(fact_key: str, payload: str) -> str:
    return hashlib.sha256(f"{METHOD}|{fact_key}|{payload}".encode()).hexdigest()[:16]


def derive(conn: sqlite3.Connection, words: list[str]) -> list[dict[str, Any]]:
    """Measure each word and decide whether it earns a claim."""
    corpus = ParallelCorpus(conn)
    out: list[dict[str, Any]] = []
    for w in words:
        r = corpus.candidates(w, top=4, min_support=3)
        if r.get("kind") == "function" or not r.get("candidates"):
            continue
        best = r["candidates"][0]
        if r["support"] < MIN_SUPPORT or best["coverage"] < MIN_COVERAGE or best["lift"] < MIN_LIFT:
            continue
        dict_row = conn.execute(
            "SELECT english, source FROM dictionary WHERE LOWER(zolai)=LOWER(?) LIMIT 1", (w,)
        ).fetchone()
        wiki = []
        try:
            import sys as _s

            _s.path.insert(0, str(REPO_ROOT / "scripts"))
            from index_lexicon import wiki_wordlist as _wl

            wiki = sorted({w2["gloss"] for w2 in _wl(w)})
        except Exception:
            wiki = []
        dg = (dict_row["english"] if dict_row else "") or ""
        agrees = best["english"].lower() in dg.lower()
        contested = bool(dg) and not agrees
        out.append(
            {
                "word": w,
                "gloss": best["english"],
                "support": r["support"],
                "coverage": best["coverage"],
                "lift": best["lift"],
                "refs": r["refs"],
                "dictionary_gloss": dg or None,
                "dictionary_source": dict_row["source"] if dict_row else None,
                "wiki_glosses": wiki,
                "corroborated_by_wiki": any(best["english"].lower() in g.lower() for g in wiki),
                "contested": contested,
            }
        )
    return out


def publish(
    conn: sqlite3.Connection, items: list[dict[str, Any]], *, apply: bool
) -> dict[str, int]:
    counts = {"evidence": 0, "claims": 0, "links": 0, "skipped": 0}
    now = _now()
    for it in items:
        w, gloss = it["word"], it["gloss"]
        fact_key = f"gloss:{w}|{gloss}"
        payload = json.dumps(
            {
                k: it[k]
                for k in (
                    "word",
                    "gloss",
                    "support",
                    "coverage",
                    "lift",
                    "dictionary_gloss",
                    "dictionary_source",
                    "wiki_glosses",
                    "contested",
                )
            },
            ensure_ascii=False,
        )
        conf = round(min(0.9, 0.5 + it["coverage"] / 2), 2)

        if apply:
            prov = _prov_hash(fact_key, payload)
            existing = conn.execute(
                "SELECT id FROM foundation_evidence WHERE fact_type='word' "
                "AND fact_key=? AND source=? AND method=?",
                (fact_key, SOURCE, METHOD),
            ).fetchone()
            if existing:
                ev_id = existing[0]
                conn.execute(
                    "UPDATE foundation_evidence SET confidence=?, provenance_hash=?, "
                    "payload=?, created_at=?, observed_text=? WHERE id=?",
                    (conf, prov, payload, now, f"{w} → {gloss}", ev_id),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO foundation_evidence
                           (fact_type, fact_key, tier, source, confidence,
                            provenance_hash, payload, created_at, method, extractor,
                            observed_text)
                       VALUES ('word', ?, 3, ?, ?, ?, ?, ?, ?, 'learn_from_parallel.py', ?)
                       RETURNING id""",
                    (fact_key, SOURCE, conf, prov, payload, now, METHOD, f"{w} → {gloss}"),
                ).fetchone()
                ev_id = cur[0]
            counts["evidence"] += 1

            note = (
                f"parallel-gloss: {it['support']} sentences, coverage "
                f"{it['coverage']:.2f}, lift {it['lift']:.0f}; refs "
                f"{', '.join(it['refs'][:3])}"
            )
            if it["contested"]:
                note += (
                    f"; CONTESTS dictionary {w!r}={it['dictionary_gloss']!r} "
                    f"[{it['dictionary_source']}] — needs linguist review, "
                    f"not auto-corrected"
                )
            if it["corroborated_by_wiki"]:
                note += "; corroborated by zolai-wiki wordlist"

            cur = conn.execute(
                """INSERT INTO knowledge_claims
                       (claim_type, subject, predicate, object, confidence,
                        status, evidence_ids, source_ids, notes, version,
                        created_at, updated_at)
                   VALUES ('lexicon', ?, ?, NULL, ?, 'CANDIDATE', ?, '[]', ?, 1, ?, ?)
                   ON CONFLICT(claim_type, subject, predicate, COALESCE(object,''))
                   DO UPDATE SET confidence = excluded.confidence,
                                 notes = excluded.notes,
                                 updated_at = excluded.updated_at
                   RETURNING id""",
                (f"word:{w}", f"gloss:{gloss}", conf, json.dumps([ev_id]), note, now, now),
            ).fetchone()
            claim_id = (
                cur[0]
                if cur
                else conn.execute(
                    "SELECT id FROM knowledge_claims WHERE claim_type='lexicon' "
                    "AND subject=? AND predicate=?",
                    (f"word:{w}", f"gloss:{gloss}"),
                ).fetchone()[0]
            )
            counts["claims"] += 1

            conn.execute(
                "INSERT OR IGNORE INTO claim_evidence (claim_id, evidence_id, role, created_at) "
                "VALUES (?,?, 'supports', ?)",
                (claim_id, ev_id, now),
            )
            counts["links"] += 1
        else:
            print(
                f"  [plan] word:{w} gloss:{gloss}  cov={it['coverage']:.2f} "
                f"lift={it['lift']:.0f} sup={it['support']} "
                f"{'CONTESTS ' + repr(it['dictionary_gloss']) if it['contested'] else ''}"
            )
            counts["evidence"] += 1

    if apply:
        conn.commit()
    return counts


def revert(conn: sqlite3.Connection) -> int:
    """Delete only the rows this script created."""
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM foundation_evidence WHERE method=?", (METHOD,)
        ).fetchall()
    ]
    if not ids:
        print("nothing to revert")
        return 0
    q = ",".join("?" * len(ids))
    n_links = conn.execute(f"DELETE FROM claim_evidence WHERE evidence_id IN ({q})", ids).rowcount
    n_claims = conn.execute(
        "DELETE FROM knowledge_claims WHERE claim_type='lexicon' "
        "AND predicate LIKE 'gloss:%' AND notes LIKE 'parallel-gloss:%'"
    ).rowcount
    n_ev = conn.execute(f"DELETE FROM foundation_evidence WHERE method={q}", ids).rowcount
    conn.commit()
    print(f"reverted: {n_ev} evidence, {n_links} links, {n_claims} claims")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write (default: plan only)")
    ap.add_argument("--revert", action="store_true", help="remove rows this script made")
    ap.add_argument("--words", type=Path, default=REPO_ROOT / "scripts" / "gloss_words.txt")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()

    if not args.words.is_file():
        print(f"no word list at {args.words}", file=sys.stderr)
        return 2
    words = [
        line.strip().lower()
        for line in args.words.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]

    ro = open_db()
    try:
        items = derive(ro, words)
    finally:
        ro.close()
    if args.revert:
        rw = sqlite3.connect(str(resolve_db_path()))
        rw.row_factory = sqlite3.Row
        try:
            return revert(rw)
        finally:
            rw.close()
    print(
        f"core db: {resolve_db_path()}\n"
        f"{len(items)} of {len(words)} words clear the evidence bar "
        f"(support≥{MIN_SUPPORT}, coverage≥{MIN_COVERAGE}, lift≥{MIN_LIFT})\n",
        file=sys.stderr,
    )
    rw = sqlite3.connect(str(resolve_db_path()))
    rw.row_factory = sqlite3.Row
    try:
        counts = publish(rw, items, apply=args.apply)
    finally:
        rw.close()
    if args.as_json:
        print(json.dumps({"items": items, "counts": counts}, indent=2, ensure_ascii=False))
    if args.apply:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as fh:
            for it in items:
                fh.write(json.dumps({**it, "written_at": _now()}, ensure_ascii=False) + "\n")
        print(
            f"\nwrote {counts['evidence']} evidence, {counts['claims']} claims, "
            f"{counts['links']} links; ledger → {LEDGER}"
        )
    else:
        print(f"\nplan only ({len(items)} claims). Re-run with --apply to write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
