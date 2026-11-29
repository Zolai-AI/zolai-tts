"""Core-compatibility checks (db/checks.py) used by `zolai-tts setup db`."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from zolai_tts.db.checks import CoreCompatError, assert_core_data_compat


def _db(tmp_path: Path, statements: list[str]) -> Path:
    path = tmp_path / "t.db"
    conn = sqlite3.connect(path)
    for stmt in statements:
        conn.execute(stmt)
    conn.commit()
    conn.close()
    return path


class TestHappyPath:
    def test_clean_store_passes(self, tmp_path):
        path = _db(tmp_path, ["CREATE TABLE runs (id TEXT PRIMARY KEY)"])
        report = assert_core_data_compat(path)
        assert report["registry"] == []
        assert report["tables"] == ["runs"]
        assert report["warnings"]  # registry absent is a warning, not an error

    def test_registry_tables_pass(self, tmp_path):
        from zolai_tts.registry import ensure_tables

        path = tmp_path / "core.db"
        sqlite3.connect(path).close()
        ensure_tables(path)
        report = assert_core_data_compat(path, require_registry=True)
        assert set(report["registry"]) == {"tts_voices", "tts_generations"}


class TestBuilderTables:
    def test_entries_table_is_rejected(self, tmp_path):
        path = _db(tmp_path, ["CREATE TABLE entries (id INTEGER PRIMARY KEY, word TEXT)"])
        with pytest.raises(CoreCompatError, match="builder tables"):
            assert_core_data_compat(path)

    def test_stems_and_pos_gold_rejected(self, tmp_path):
        path = _db(
            tmp_path,
            [
                "CREATE TABLE stems (id INTEGER PRIMARY KEY)",
                "CREATE TABLE pos_gold (id INTEGER PRIMARY KEY)",
            ],
        )
        with pytest.raises(CoreCompatError, match="builder tables"):
            assert_core_data_compat(path)


class TestRegistryPresence:
    def test_require_registry_without_tables(self, tmp_path):
        path = _db(tmp_path, ["CREATE TABLE runs (id TEXT PRIMARY KEY)"])
        with pytest.raises(CoreCompatError, match="registry tables missing"):
            assert_core_data_compat(path, require_registry=True)

    def test_partial_columns_rejected(self, tmp_path):
        path = _db(
            tmp_path,
            [
                "CREATE TABLE tts_voices (id INTEGER PRIMARY KEY, voice_key TEXT)",
                "CREATE TABLE tts_generations (id INTEGER PRIMARY KEY)",
            ],
        )
        with pytest.raises(CoreCompatError, match="missing core columns"):
            assert_core_data_compat(path, require_registry=True)


class TestMissingFile:
    def test_nonexistent_path(self, tmp_path):
        with pytest.raises(CoreCompatError, match="database not found"):
            assert_core_data_compat(tmp_path / "ghost.db")

    def test_check_is_read_only(self, tmp_path):
        path = _db(
            tmp_path,
            [
                "CREATE TABLE tts_voices (id INTEGER PRIMARY KEY, voice_key TEXT UNIQUE, "
                "provider TEXT, provider_voice_id TEXT, style_default TEXT, "
                "is_active INTEGER DEFAULT 1, legal_status TEXT DEFAULT 'unverified', "
                "legal_notes TEXT, created_at TEXT, updated_at TEXT)",
                "CREATE TABLE tts_generations (id INTEGER PRIMARY KEY, voice_id INTEGER, "
                "batch_id TEXT, input_sha256 TEXT, source_ref TEXT, model TEXT, "
                "api_version TEXT, style TEXT, manifest_path TEXT, created_at TEXT)",
            ],
        )
        assert_core_data_compat(path, require_registry=True)
        # File untouched: modification time unchanged after a second run.
        mtime = path.stat().st_mtime_ns
        assert_core_data_compat(path, require_registry=True)
        assert path.stat().st_mtime_ns == mtime
