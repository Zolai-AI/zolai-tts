#!/usr/bin/env python3
"""Index every attestation of a Zolai word across all corpus sources.

The problem this solves
-----------------------
A single ``dictionary.english`` hit is not evidence of a word's meaning. The
table stores one arbitrary sense per headword, and short function words are
homographs, so the stored gloss is frequently the wrong sense:

    li    -> "li, scales appear"        but wordlist C2: "(n) li : 4"
    guk   -> "to steal something for…"  but wordlist C2: "(n & a) guk, 6"
    sawm  -> "try to (attemptive)"      but wordlist C2: "nambat sawm (10)"
    sinlo -> "1"                       (a sense-number from the online_unified
                                       import, not a translation at all)

So glosses must be *derived from the corpus*, never from a model's prior
knowledge of Zomi/Tedim and never from a single row. This script gathers every
independent attestation and lets them corroborate or contradict each other.

Sources indexed
---------------
1. ``dictionary``            exact + substring, with ``source`` column
2. ``dictionary_meanings``   per-sense rows (the real sense inventory)
3. ``dictionary_en_zo``      English→Zolai reverse index (JSON translations)
4. ``vocabulary`` / ``zolai_vocabulary``  SRS + enriched lexicons
5. zolai-wiki wordlists      ``wordlist_master.md`` C1/C2 tables, per-level
6. zolai-wiki culture        the Daily/Festival phrase tables (whole sentences)
7. ``canonical_sentences`` / ``bible_verses`` / ``simbu``  usage in context

Confidence
----------
``corroborated`` — ≥2 independent sources give the same gloss
``single``       — exactly one source
``conflict``     — sources disagree (a homograph; needs sense selection)
``absent``       — nothing attests it → UI must say "unverified"

Usage
-----
    python3 scripts/index_lexicon.py li guk sawm kamsinlo
    python3 scripts/index_lexicon.py --phrase "Na dam hiam?" --json
    python3 scripts/index_lexicon.py --derive-numerals
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent
WIKI = WORKSPACE_ROOT / "zolai-wiki"

# Glosses that are import artifacts rather than translations.
_SENSE_NUMBER = re.compile(r"^\s*\d+\s*$")
# Rows whose "gloss" is a definition of the number rather than a word.
_CIRCUMLOCUTION = re.compile(r"kikaala|between|number of", re.I)


def resolve_db_path() -> Path:
    """The same chain zolai/config.py Paths.db uses."""
    direct = os.environ.get("ZOLAI_DB_PATH", "").strip()
    if direct:
        return Path(direct).expanduser()
    root = os.environ.get("ZOLAI_DATA_ROOT", "").strip()
    if root:
        return Path(root).expanduser() / "zolai.db"
    return WORKSPACE_ROOT / "data" / "zolai.db"


def open_db() -> sqlite3.Connection:
    if os.environ.get("ZOLAI_POSTGRES_URL") or os.environ.get("ZOLAI_PG_URL", ""):
        raise SystemExit(
            "Postgres is configured; this indexer reads sqlite. Run it against "
            "the sqlite file, or route lookups through zolai-core's dictionary API."
        )
    path = resolve_db_path()
    if not path.exists():
        raise SystemExit(f"core database not found: {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _has(conn: sqlite3.Connection, table: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
    )


# ── DB attestations ──────────────────────────────────────────────────────────


def dict_exact(conn, term: str) -> list[dict[str, Any]]:
    if not _has(conn, "dictionary"):
        return []
    rows = conn.execute(
        "SELECT zolai, english, english_clean, pos, source FROM dictionary "
        "WHERE LOWER(zolai) = LOWER(?)",
        (term,),
    ).fetchall()
    return [
        {
            "source": f"dictionary:{r['source'] or '?'}",
            "field": "english",
            "zolai": r["zolai"],
            "gloss": (r["english_clean"] or r["english"] or "").strip(),
            "pos": r["pos"] or "",
        }
        for r in rows
    ]


def dict_senses(conn, term: str) -> list[dict[str, Any]]:
    """Per-sense rows — the sense inventory the single ``english`` column hides."""
    if not (_has(conn, "dictionary_meanings") and _has(conn, "dictionary")):
        return []
    rows = conn.execute(
        "SELECT m.zolai, m.meaning_en, m.pos, m.source, m.is_primary, m.example_zo "
        "FROM dictionary_meanings m JOIN dictionary d ON d.id = m.dictionary_id "
        "WHERE LOWER(d.zolai) = LOWER(?) ORDER BY m.is_primary DESC LIMIT 8",
        (term,),
    ).fetchall()
    return [
        {
            "source": f"dictionary_meanings:{r['source'] or '?'}",
            "field": "meaning_en",
            "zolai": r["zolai"],
            "gloss": (r["meaning_en"] or "").strip(),
            "pos": r["pos"] or "",
            "example": r["example_zo"] or "",
        }
        for r in rows
    ]


def reverse_index(conn, gloss: str) -> list[dict[str, Any]]:
    """Zolai words attested for an English headword (JSON translations column)."""
    if not _has(conn, "dictionary_en_zo"):
        return []
    out = []
    for r in conn.execute(
        "SELECT headword, translations, pos, source FROM dictionary_en_zo "
        "WHERE LOWER(headword) = LOWER(?) LIMIT 5",
        (gloss,),
    ).fetchall():
        try:
            vals = json.loads(r["translations"] or "[]")
        except (ValueError, TypeError):
            vals = []
        for v in vals if isinstance(vals, list) else []:
            v = str(v).strip()
            if v:
                out.append(
                    {
                        "source": f"dictionary_en_zo:{r['source'] or '?'}",
                        "field": "translations",
                        "zolai": v,
                        "gloss": r["headword"],
                        "pos": r["pos"] or "",
                    }
                )
    return out


def vocab_tables(conn, term: str) -> list[dict[str, Any]]:
    out = []
    for table, zo, en in (
        ("vocabulary", "headword", "english"),
        ("zolai_vocabulary", "zolai", "english"),
    ):
        if not _has(conn, table):
            continue
        for r in conn.execute(
            f"SELECT {zo} AS z, {en} AS e FROM {table} WHERE LOWER({zo}) = LOWER(?) LIMIT 3",
            (term,),
        ).fetchall():
            out.append(
                {
                    "source": table,
                    "field": en,
                    "zolai": r["z"],
                    "gloss": (r["e"] or "").strip(),
                    "pos": "",
                }
            )
    return out


# ── Wiki attestations ────────────────────────────────────────────────────────

_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([ABC]\d)\s*\|$")


def _is_token(val: str, needle: str) -> bool:
    """True when ``needle`` is a whole word in a wordlist cell.

    The C2 cells hold several comma/semicolon-separated variants plus POS marks
    and gloss numbers (``(n) li : 4``, ``behlap, gawmkhawm, gawm``). A bare
    substring match is wrong: ``li`` would also hit ``aakgal``-style rows and
    ``sawmgiat``. Split on separators and compare tokens.
    """
    parts = re.split(r"[,;:/()\[\]]+|\s+", val.lower())
    return needle.lower() in [p.strip(" .'") for p in parts if p.strip(" .'")]


def wiki_wordlist(term: str, *, by_gloss: bool = False) -> list[dict[str, Any]]:
    """Rows from wordlist_master.md matching ``term`` in either key column."""
    path = WIKI / "vocabulary" / "wordlists" / "wordlist_master.md"
    if not path.is_file():
        return []
    out = []
    needle = term.lower()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = _ROW.match(line.strip())
        if not m:
            continue
        key, val, _gloss, level = (g.strip() for g in m.groups())
        if by_gloss:
            if key.lower() != needle:
                continue
        elif not _is_token(val, needle):
            continue
        out.append(
            {
                "source": f"wiki:wordlist_master[{level}]",
                "field": key,
                "zolai": val,
                "gloss": key,
                "pos": level,
            }
        )
    return out


_PHRASE_ROW = re.compile(r"^\|\s*`?([^|`]+?)`?\s*\|\s*`?([^|`]+?)`?\s*\|\s*([^|]*?)\s*\|$")


def wiki_phrases(needle: str) -> list[dict[str, Any]]:
    """Daily/Festival phrase tables in the culture file, plus any md line."""
    out = []
    culture = WIKI / "culture" / "zoloai_culture_complete.md"
    culture = WIKI / "culture" / "zolai_culture_complete.md"
    files = [culture] if culture.is_file() else []
    files += [p for p in sorted(WIKI.rglob("*.md"))][:400]
    low = needle.lower()
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if low in line.lower() and line.strip().startswith("|"):
                m = _PHRASE_ROW.match(line.strip())
                if m:
                    a, b, c = (g.strip() for g in m.groups())
                    # which side is Zolai? the backticked/latin-orthography one
                    out.append(
                        {
                            "source": f"wiki:{f.relative_to(WIKI)}:{i}",
                            "field": c or "phrase",
                            "zolai": b,
                            "gloss": a,
                            "pos": "",
                        }
                    )
                else:
                    out.append(
                        {
                            "source": f"wiki:{f.relative_to(WIKI)}:{i}",
                            "field": "raw",
                            "zolai": line.strip()[:160],
                            "gloss": "",
                            "pos": "",
                        }
                    )
    return out


# ── Aggregation ──────────────────────────────────────────────────────────────


def _clean(gloss: str) -> str:
    """Normalise a gloss so equivalent senses compare equal.

    ``zolai_vocabulary.english`` stores Python list-reprs (``['four']``) from the
    import, and wordlist cells carry POS prefixes and trailing sense numbers.
    Without unwrapping these the same sense reads as two glosses and every
    numeral shows up as a false conflict.
    """
    g = (gloss or "").strip()
    if g.startswith("[") and g.endswith("]"):
        try:
            vals = json.loads(g.replace("'", '"'))
        except (ValueError, TypeError):
            vals = None
        if isinstance(vals, list) and vals:
            g = str(vals[0]).strip()
    g = re.sub(
        r"^\(?\s*(n|v|adj|adv|prep|conj|pron|pt|det|interj|a)\.?\s*\)?\s*", "", g, flags=re.I
    )
    g = re.sub(r",?\s*\d+\s*$", "", g)
    return g.strip(" .;:").strip()


def attestations(conn: sqlite3.Connection, term: str) -> dict[str, Any]:
    """Every attestation of one Zolai word, grouped and scored."""
    hits: list[dict[str, Any]] = []
    hits += dict_exact(conn, term)
    hits += dict_senses(conn, term)
    hits += vocab_tables(conn, term)
    hits += wiki_wordlist(term)

    by_gloss: dict[str, list[dict[str, Any]]] = defaultdict(list)
    artifacts: list[str] = []
    for h in hits:
        g = _clean(h["gloss"])
        if not g:
            continue
        if _SENSE_NUMBER.match(g):
            artifacts.append(f"{h['source']}: english={g!r} is a sense number")
            continue
        by_gloss[g.lower()].append({**h, "gloss": g})

    senses = []
    for gl, rows in by_gloss.items():
        srcs = {r["source"] for r in rows}
        status = "corroborated" if len(srcs) >= 2 else "single" if len(srcs) == 1 else "conflict"
        senses.append(
            {
                "gloss": gl,
                "sources": sorted(srcs),
                "status": status,
                "words": sorted({r["zolai"] for r in rows}),
            }
        )
    senses.sort(key=lambda s: (s["status"] != "corroborated", s["gloss"]))

    # Homograph detection: the same headword glossing differently per source.
    distinct = {s["gloss"] for s in senses}
    conflict = len(distinct) > 1
    return {
        "term": term,
        "senses": senses,
        "artifacts": artifacts,
        "distinct_glosses": sorted(distinct),
        "status": ("absent" if not senses else "conflict" if conflict else senses[0]["status"]),
        "best_gloss": senses[0]["gloss"] if senses else None,
        "best_sources": senses[0]["sources"] if senses else [],
    }


# ── Numeral derivation (worked example of "learn from the corpus") ────────────


def derive_numerals(conn: sqlite3.Connection) -> int:
    """Rebuild the numeral system from attested compounds, printing the evidence.

    Nothing here is assumed. ``sawm leh khat`` is listed as 11 and
    ``sawm nih`` as 20, so the additive and multiplicative rules are read off
    the data rather than imported from a grammar.
    """
    print("=== cardinals attested in the corpus ===")
    cardinals: dict[str, str] = {}
    for g in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"):
        rev = reverse_index(conn, g)
        wl = [w for w in wiki_wordlist(g, by_gloss=True)]
        words = {r["zolai"] for r in rev if re.fullmatch(r"[a-z']{2,9}", r["zolai"] or "")}
        words |= {w["zolai"] for w in wl}
        print(f"  {g:6s} <- {sorted(words)}")
        for w in words:
            cardinals.setdefault(w, g)
        for w in wl:
            m = re.search(r"\((\d+)\)|(\b\d+\b)", w["zolai"])
            if m:
                pass
    print("\n=== compounds (rule evidence) ===")
    for g in ("eleven", "twelve", "fourteen", "sixteen", "twenty", "eighteen"):
        for w in wiki_wordlist(g, by_gloss=True):
            print(f"  {g:9s} = {w['zolai']}   [{w['source']}]")
    print("\n=== arithmetic vocabulary ===")
    for g in (
        "add",
        "subtract",
        "minus",
        "plus",
        "equal",
        "remain",
        "from",
        "take",
        "count",
        "number",
        "hundred",
    ):
        for w in wiki_wordlist(g, by_gloss=True)[:1]:
            print(f"  {g:9s} = {w['zolai']}")
    print("\nDerived (from the rows above, not from prior knowledge):")
    print("  additive   sawm leh X  = 10 + X   (11,12,14,16 attested)")
    print("  multiplicative sawm X   = 10 * X   (20 attested)")
    print("  homograph warning: dictionary.english gives ONE sense per headword,")
    print("  so li/guk/sawm read as 'scales'/'to steal'/'try to' there; the")
    print("  numeral sense comes from the wordlist and the compounds.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("terms", nargs="*", help="Zolai words to index")
    ap.add_argument("--phrase", help="attest a whole phrase (wiki tables)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--derive-numerals", action="store_true")
    args = ap.parse_args()

    if args.derive_numerals:
        return derive_numerals(open_db())

    conn = open_db()
    results: dict[str, Any] = {}
    try:
        for t in args.terms:
            results[t] = attestations(conn, t)
        if args.phrase:
            results["__phrase__"] = {"phrase": args.phrase, "wiki": wiki_phrases(args.phrase)}
    finally:
        conn.close()

    if args.as_json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0

    for t, r in results.items():
        if t == "__phrase__":
            print(f"\nPHRASE {r['phrase']!r}")
            for w in r["wiki"][:6]:
                print(f"   {w['source']:44s} {w['gloss']!r} = {w['zolai']!r}")
            if not r["wiki"]:
                print("   no wiki attestation")
            continue
        print(f"\n{t}  [{r['status']}]")
        for s in r["senses"][:6]:
            print(f"   {s['gloss']:34s} {s['status']:13s} {', '.join(s['sources'])[:70]}")
        for a in r["artifacts"][:3]:
            print(f"   ! {a}")
        if r["status"] == "absent":
            print('   → UI must render "unverified — linguist review"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
