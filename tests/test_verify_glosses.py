"""Tests for scripts/verify_glosses.py core helpers."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from verify_glosses import extract_prompts_from_tsx, extract_words, load_claims  # noqa: E402


def test_extract_words_strips_parens():
    assert extract_words("Inn (house) kikhawm") == ["inn", "kikhawm"]
    assert extract_words("Ka min (my name) Topa") == ["ka", "min", "topa"]


def test_extract_prompts_from_tsx(tmp_path):
    p = tmp_path / "x.tsx"
    p.write_text("const A={text:'Khat nih thum'}; const B={text: \"Topa hoih hi\"};")
    assert extract_prompts_from_tsx(p) == ["Khat nih thum", "Topa hoih hi"]


def test_load_claims_groups_by_word(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE knowledge_claims (subject TEXT, predicate TEXT, status TEXT, "
        "confidence REAL, notes TEXT, claim_type TEXT)"
    )
    conn.execute(
        "INSERT INTO knowledge_claims VALUES "
        "('word:inn','gloss:house','CANDIDATE',0.9,'parallel-gloss: x','lexicon')"
    )
    conn.execute(
        "INSERT INTO knowledge_claims VALUES "
        "('word:inn','gloss:home','CANDIDATE',0.5,"
        "'parallel-gloss: y; CONTESTS dictionary','lexicon')"
    )
    conn.execute(
        "INSERT INTO knowledge_claims VALUES ('word:foo','type:bar','CANDIDATE',0.9,'','other')"
    )
    conn.commit()
    claims = load_claims(conn)
    assert set(claims.keys()) == {"inn"}
    assert len(claims["inn"]) == 2
    conn.close()
