"""TTS registry write-path tests: schema, upsert, audit trail, publish gate.

These mirror what zolai-core's read side (``GET /api/v1/tts/*``) and its
``bulk_upsert`` contract expect, verified against a throwaway SQLite store.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from zolai_tts import registry
from zolai_tts.data.provenance import build_manifest, write_manifest


@pytest.fixture()
def store(tmp_path: Path) -> Path:
    db = tmp_path / "core.db"
    sqlite3.connect(db).close()  # empty file; ensure_tables creates the schema
    registry.ensure_tables(db)
    return db


def _rows(db: Path, sql: str, params: tuple = ()):  # noqa: ANN001
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


class TestSchema:
    def test_creates_tables_and_indexes(self, store):
        names = {
            r["name"] for r in _rows(store, "SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"tts_voices", "tts_generations", "data_audit_log"} <= names
        indexes = {
            r["name"] for r in _rows(store, "SELECT name FROM sqlite_master WHERE type='index'")
        }
        assert "ix_tts_voices_provider" in indexes
        assert "ix_tts_generations_batch" in indexes

    def test_voice_columns_match_core(self, store):
        from zolai_tts.db.checks import VOICE_COLUMNS

        cols = {r["name"] for r in _rows(store, "PRAGMA table_info(tts_voices)")}
        assert cols == VOICE_COLUMNS

    def test_ensure_tables_is_idempotent_and_keeps_rows(self, tmp_path):
        db = tmp_path / "core.db"
        sqlite3.connect(db).close()
        registry.ensure_tables(db)
        registry.register_voice(db, voice_key="v1", provider="piper", provider_voice_id="en_US-amy")
        registry.ensure_tables(db)
        assert _rows(db, "SELECT voice_key FROM tts_voices") == [{"voice_key": "v1"}]

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(registry.RegistryError, match="not found"):
            registry.ensure_tables(tmp_path / "nope.db")


class TestRegisterVoice:
    def test_insert_and_update_are_idempotent(self, store):
        row = registry.register_voice(
            store,
            voice_key="tedim-1",
            provider="openrouter",
            provider_voice_id="heygen-default-1",
            style_default="narration",
        )
        assert row["created"] is True
        assert row["legal_status"] == "unverified"

        again = registry.register_voice(
            store,
            voice_key="tedim-1",
            provider="openrouter",
            provider_voice_id="heygen-default-2",
            legal_status="verified",
        )
        assert again["created"] is False
        assert again["id"] == row["id"]
        assert again["provider_voice_id"] == "heygen-default-2"
        assert again["legal_status"] == "verified"
        assert len(_rows(store, "SELECT id FROM tts_voices")) == 1

    def test_audit_rows_written(self, store):
        registry.register_voice(store, voice_key="a", provider="piper", provider_voice_id="x")
        registry.register_voice(store, voice_key="a", provider="piper", provider_voice_id="y")
        audit = _rows(store, "SELECT table_name, field, reason FROM data_audit_log")
        assert [r["field"] for r in audit] == ["bulk_upsert_insert", "bulk_upsert_update"]
        assert all(r["reason"] == "bulk_upsert:zolai-tts" for r in audit)
        assert all(r["table_name"] == "tts_voices" for r in audit)

    def test_validation(self, store):
        with pytest.raises(ValueError, match="voice_key"):
            registry.register_voice(store, voice_key="", provider="piper", provider_voice_id="x")
        with pytest.raises(ValueError, match="provider"):
            registry.register_voice(store, voice_key="v", provider="", provider_voice_id="x")

    def test_timestamps_are_iso_utc(self, store):
        row = registry.register_voice(store, voice_key="t", provider="piper", provider_voice_id="p")
        assert row["created_at"].endswith("+00:00")
        assert "T" in row["created_at"]


class TestLogGeneration:
    def test_requires_registered_voice(self, store):
        with pytest.raises(registry.RegistryError, match="not registered"):
            registry.log_generation(
                store,
                voice_key="ghost",
                batch_id="b1",
                model="heygen/heygen-voice-1-turbo:free",
                items=[{"id": "i1", "sha256": "aa"}],
            )

    def test_insert_then_upsert(self, store):
        registry.register_voice(store, voice_key="v", provider="openrouter", provider_voice_id="hg")
        items = [
            {"id": "i1", "sha256": "aa", "style": "narration"},
            {"id": "i2", "sha256": "bb"},
        ]
        first = registry.log_generation(store, voice_key="v", batch_id="b1", model="m", items=items)
        assert first.as_dict() == {"inserted": 2, "updated": 0, "errors": 0}

        second = registry.log_generation(
            store, voice_key="v", batch_id="b1", model="m2", items=items
        )
        assert second.as_dict() == {"inserted": 0, "updated": 2, "errors": 0}
        rows = _rows(store, "SELECT model FROM tts_generations")
        assert [r["model"] for r in rows] == ["m2", "m2"]

    def test_skips_items_without_sha(self, store):
        registry.register_voice(store, voice_key="v", provider="openrouter", provider_voice_id="hg")
        write = registry.log_generation(
            store,
            voice_key="v",
            batch_id="b1",
            model="m",
            items=[{"id": "good", "sha256": "aa"}, {"id": "bad"}],
        )
        assert (write.inserted, write.errors) == (1, 1)

    def test_foreign_key_to_voice(self, store):
        voice = registry.register_voice(
            store, voice_key="v", provider="openrouter", provider_voice_id="hg"
        )
        registry.log_generation(
            store, voice_key="v", batch_id="b1", model="m", items=[{"id": "i", "sha256": "aa"}]
        )
        rows = _rows(store, "SELECT voice_id, batch_id, manifest_path FROM tts_generations")
        assert rows[0]["voice_id"] == voice["id"]
        assert rows[0]["batch_id"] == "b1"


class TestPublishManifest:
    def test_publish_roundtrip(self, tmp_path):
        db = tmp_path / "core.db"
        sqlite3.connect(db).close()
        registry.ensure_tables(db)
        manifest = build_manifest(
            batch_id="batch-9",
            seed=1,
            provider="openrouter",
            model="heygen/heygen-voice-1-turbo:free",
            voice_key="tedim-narrator",
            legal_status="unverified",
            items=[
                {
                    "id": "t1", "text": "Dam maw?", "sha256": "a1", "tags": [],
                    "style": None, "audio_path": "artifacts/x/t1.wav",
                },
                {
                    "id": "t2", "text": "Khop thiam.", "sha256": "a2", "tags": [],
                    "style": "warm", "audio_path": "artifacts/x/t2.wav",
                },
            ],
            input_path="inputs.jsonl",
        )
        mpath = write_manifest(tmp_path / "manifests" / "batch-9.json", manifest)
        manifest["manifest_path"] = str(mpath)

        result = registry.publish_manifest(db, manifest, provider_voice_id="heygen-default-1")
        assert result["publishable"] is False
        assert result["items"]["inserted"] == 2

        voices = _rows(db, "SELECT * FROM tts_voices")
        assert voices[0]["voice_key"] == "tedim-narrator"
        assert voices[0]["provider_voice_id"] == "heygen-default-1"
        notes = json.loads(voices[0]["legal_notes"])
        assert notes["manifest"] == str(mpath)

        gens = _rows(db, "SELECT style, manifest_path FROM tts_generations ORDER BY input_sha256")
        assert gens[0]["style"] is None
        assert gens[1]["style"] == "warm"
        assert gens[0]["manifest_path"] == str(mpath)

    def test_verified_voice_reports_publishable(self, tmp_path):
        db = tmp_path / "core.db"
        sqlite3.connect(db).close()
        registry.ensure_tables(db)
        manifest = build_manifest(
            batch_id="b",
            seed=0,
            provider="piper",
            model="en_US-lessac-medium",
            voice_key="lessac-zolai",
            legal_status="verified",
            items=[
                {"id": "t", "text": "x", "sha256": "s", "tags": [], "style": None,
                 "audio_path": "a.wav"},
            ],
            input_path="in.jsonl",
        )
        result = registry.publish_manifest(db, manifest)
        assert result["publishable"] is True

    def test_missing_fields_raise(self, store):
        with pytest.raises(registry.RegistryError, match="manifest is missing"):
            registry.publish_manifest(store, {"provider": "piper"})


class TestSummary:
    def test_counts(self, store):
        registry.register_voice(store, voice_key="v1", provider="piper", provider_voice_id="p1")
        registry.register_voice(
            store, voice_key="v2", provider="piper", provider_voice_id="p2",
            legal_status="verified",
        )
        registry.register_voice(
            store, voice_key="v3", provider="piper", provider_voice_id="p3",
            is_active=False,
        )
        registry.log_generation(
            store,
            voice_key="v1",
            batch_id="b1",
            model="m",
            items=[{"id": "i", "sha256": "x"}, {"id": "j", "sha256": "y"}],
        )
        summary = registry.registry_summary(store)
        assert summary["ok"] is True
        assert summary["voices"] == {"total": 3, "active": 2, "verified": 1}
        assert summary["generations"] == {"total": 2, "batches": 1}

    def test_missing_table_reports_error(self, tmp_path):
        db = tmp_path / "bare.db"
        sqlite3.connect(db).close()
        summary = registry.registry_summary(db)
        assert summary["ok"] is False
        assert "tts_voices" in summary["error"]


class TestDefaultRegistryDb:
    def test_env_wins(self, tmp_path, monkeypatch):
        path = tmp_path / "shared.db"
        sqlite3.connect(path).close()
        monkeypatch.setenv("ZOLAI_DB_PATH", str(path))
        assert registry.default_registry_db() == str(path)

    def test_none_when_env_unset_and_store_absent(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ZOLAI_DB_PATH", raising=False)
        monkeypatch.setenv("ZOLAI_TTS_DB_URL", f"sqlite:///{tmp_path}/does-not-exist.db")
        result = registry.default_registry_db()
        assert result is None or Path(result).exists()
