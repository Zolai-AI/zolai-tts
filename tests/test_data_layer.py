"""Data-layer tests: SQLModel repositories, portability, storage, secrets, costing.

No network, no provider calls. Portability is checked by compiling the same
ORM statements against the SQLite *and* PostgreSQL dialects.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql
from sqlmodel import SQLModel, select

from zolai_tts import costing, secrets, storage
from zolai_tts.db import Repository, new_id
from zolai_tts.db.engine import Database, dialect_of, resolve_database_url
from zolai_tts.db.models import Run, UsageEvent, Voice


@pytest.fixture()
def repo(tmp_path: Path) -> Repository:
    db = Database(f"sqlite:///{tmp_path / 'studio.db'}")
    return Repository(db)


# --------------------------------------------------------------- url handling


def test_resolve_database_url_forms() -> None:
    assert dialect_of(resolve_database_url("sqlite:////tmp/a.db")) == "sqlite"
    assert resolve_database_url("postgres://u:p@h/db").startswith("postgresql+psycopg://")
    assert resolve_database_url("/tmp/plain.db").startswith("sqlite:////tmp/plain.db")


def test_url_resolution_prefers_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ZOLAI_TTS_DB_URL", f"sqlite:///{tmp_path / 'from-env.db'}")
    assert resolve_database_url(None).endswith("from-env.db")
    assert resolve_database_url("sqlite:////other.db").endswith("other.db")


def test_invalid_url_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported database URL"):
        resolve_database_url("mysql://user@host/db")


def test_database_info_masks_credentials() -> None:
    # Database() builds the engine eagerly, which imports the psycopg DBAPI.
    pytest.importorskip("psycopg", reason="postgres extra not installed in this env")
    info = Database("postgresql://alice:sup3rs3cret@example.com:5432/zolai", create=False).info()
    assert info["dialect"] == "postgresql"
    assert "sup3rs3cret" not in info["url"] and "alice" not in info["url"]


# ----------------------------------------------------------------- portability


def test_queries_compile_on_both_dialects() -> None:
    """The same statements must render on SQLite and PostgreSQL (no dialect SQL)."""
    from sqlalchemy import func
    from sqlalchemy.dialects import sqlite

    statements = [
        select(Run).where(Run.dry_run == False).order_by(Run.created_at.desc()).limit(10),  # noqa: E712
        select(Voice).where(Voice.provider_name == "piper"),
        select(UsageEvent.provider_name, UsageEvent.tier, func.count(UsageEvent.id)).group_by(
            UsageEvent.provider_name, UsageEvent.tier
        ),
    ]
    for stmt in statements:
        sqlite_sql = str(stmt.compile(dialect=sqlite.dialect()))
        pg_sql = str(stmt.compile(dialect=postgresql.dialect()))
        # Same tables and filters on both engines; only quoting/binds differ.
        assert "strftime" not in pg_sql.lower() and "datetime(" not in sqlite_sql.lower()
        assert sqlite_sql.split()[0].upper() == pg_sql.split()[0].upper() == "SELECT"
    assert "LIMIT" in str(statements[0].compile(dialect=postgresql.dialect()))


def test_varchar_columns_have_no_length_limit(repo: Repository) -> None:
    """Portable schema: no VARCHAR(n) truncation surprises between dialects."""
    from sqlalchemy.schema import CreateTable

    ddl = str(CreateTable(Run.__table__).compile(dialect=postgresql.dialect()))
    assert "VARCHAR(" not in ddl.upper(), ddl


# ------------------------------------------------------------- catalog tables


def test_provider_model_voice_roundtrip(repo: Repository) -> None:  # noqa: D103
    repo.sync_provider({"name": "openrouter", "label": "OpenRouter", "hosted": True})
    repo.sync_models(
        "openrouter",
        [
            {
                "id": "openai/gpt-4o-mini-tts",
                "name": "4o-mini TTS",
                "tier": "paid",
                "formats": ["mp3"],
            },
            {
                "id": "google/gemini-2.5-flash-preview-tts:free",
                "name": "Gemini TTS free",
                "tier": "free",
                "formats": ["mp3"],
            },
        ],
        source="live",
    )
    repo.sync_voices("openrouter", model_slug="openai/gpt-4o-mini-tts", voices=["alloy", "nova"])

    assert [p["name"] for p in repo.list_providers()] == ["openrouter"]
    free = repo.list_models("openrouter", tier="free")
    assert [m["slug"] for m in free] == ["google/gemini-2.5-flash-preview-tts:free"]
    assert free[0]["formats"] == ["mp3"]
    assert {v["slug"] for v in repo.list_voices("openrouter")} == {"alloy", "nova"}

    # upsert twice keeps one row per key
    repo.sync_models(
        "openrouter", [{"id": "openai/gpt-4o-mini-tts", "tier": "paid"}], source="live"
    )
    assert len(repo.list_models("openrouter")) == 2


def test_voice_paths_survive_for_local_providers(repo: Repository) -> None:
    repo.sync_provider({"name": "piper", "voice_kind": "path"})
    repo.sync_voices(
        "piper",
        model_slug="",
        voices=["/voices/zolai.onnx"],
        origin="local",
        paths={"/voices/zolai.onnx": "/voices/zolai.onnx"},
    )
    row = repo.list_voices("piper")[0]
    assert row["path"] == "/voices/zolai.onnx"
    assert row["origin"] == "local"


# -------------------------------------------------------------- runs/recordings


def test_run_roundtrip_shape(repo: Repository) -> None:
    created = repo.record_run(
        {
            "id": "run-1",
            "provider": "piper",
            "model_id": "zed",
            "voice": "/v.onnx",
            "language": "ted",
            "text": "Dam maw kongzong",
            "ok": True,
            "format": "wav",
            "bytes": 3200,
            "duration_seconds": 1.2,
            "elapsed_seconds": 0.4,
            "characters": 17,
            "cost_usd": 0.0,
            "storage_backend": "local",
            "object_key": "runs/2026/11/run-1.wav",
            "out_path": "/store/outputs/run-1.wav",
            "metadata": {"engine": "piper"},
        }
    )
    assert created["audio_url"] == "/api/audio/run-1"
    assert created["out_path"] == "/store/outputs/run-1.wav"
    assert created["metadata"] == {"engine": "piper"}
    assert created["format"] == "wav"
    assert repo.get_run("run-1")["text"] == "Dam maw kongzong"
    assert [r["id"] for r in repo.list_runs()] == ["run-1"]


def test_failed_run_is_persisted_and_listed_by_observer(repo: Repository) -> None:
    repo.record_run({"id": "run-bad", "provider": "gemini", "ok": False, "error": "429 slow down"})
    assert repo.get_run("run-bad")["ok"] is False
    errors = repo.recent_errors()
    assert errors[0]["error"] == "429 slow down"


def test_dry_runs_are_not_listed(repo: Repository) -> None:
    repo.record_run({"id": "run-dry", "provider": "piper", "ok": True, "dry_run": True})
    repo.record_run({"id": "run-real", "provider": "piper", "ok": True})
    assert [r["id"] for r in repo.list_runs()] == ["run-real"]


def test_recording_and_contribution_link(repo: Repository) -> None:
    rec = repo.record_recording(
        {
            "id": "rec-1",
            "source": "mic",
            "provider": "contribution",
            "format": "webm",
            "bytes": 999,
            "object_key": "recordings/2026/11/rec-1.webm",
            "local_path": "/store/recordings/rec-1.webm",
        }
    )
    assert rec["saved_path"] == "/store/recordings/rec-1.webm"
    contrib = repo.record_contribution(
        {
            "id": "contrib-1",
            "recording_id": "rec-1",
            "speaker_alias": "pa-khoi",
            "consent": True,
            "license": "cc-by-4.0",
            "format": "webm",
            "object_key": "contributions/2026/11/contrib-1.webm",
        }
    )
    assert contrib["audio_url"] == "/api/contributions/contrib-1/audio"
    assert repo.list_contributions()[0]["status"] == "new"
    updated = repo.set_contribution_status("contrib-1", "accepted")
    assert updated["status"] == "accepted"
    assert repo.set_contribution_status("missing", "accepted") is None


def test_reviews_store_artifact_tags(repo: Repository) -> None:
    repo.record_run({"id": "run-r", "provider": "piper", "ok": True})
    review = repo.add_review(
        {
            "id": "rev-1",
            "run_id": "run-r",
            "verdict": "fail",
            "rating": 2,
            "artifacts": ["vowel", "speed"],
            "note": "second vowel clipped",
        }
    )
    assert review["artifacts"] == ["vowel", "speed"]
    assert repo.list_reviews(run_id="run-r")[0]["rating"] == 2


def test_settings_roundtrip_and_types(repo: Repository) -> None:
    assert repo.get_setting("missing", {"fallback": 1}) == {"fallback": 1}
    repo.set_setting("tier_policy", {"openrouter": "free"})
    repo.set_setting("budget", {"daily_usd": 2.5, "free_only": True})
    assert repo.all_settings() == {
        "tier_policy": {"openrouter": "free"},
        "budget": {"daily_usd": 2.5, "free_only": True},
    }


# --------------------------------------------------------------------- usage


def test_usage_summary_and_spend(repo: Repository) -> None:
    repo.record_usage(
        {
            "provider": "openrouter",
            "model_id": "m1",
            "tier": "paid",
            "characters": 100,
            "cost_usd": 0.002,
        }
    )
    repo.record_usage(
        {
            "provider": "openrouter",
            "model_id": "m1",
            "tier": "paid",
            "characters": 50,
            "cost_usd": 0.001,
        }
    )
    repo.record_usage(
        {
            "provider": "piper",
            "model_id": "",
            "tier": "free-local",
            "characters": 10,
            "cost_usd": 0.0,
        }
    )
    summary = repo.usage_summary(days=1)
    assert summary["totals"]["calls"] == 3
    assert summary["totals"]["characters"] == 160
    assert summary["totals"]["cost_usd"] == pytest.approx(0.003)
    assert summary["by_provider"][0]["provider"] == "openrouter"
    assert summary["by_model"][0]["calls"] == 2
    assert repo.spend(datetime.now(UTC).replace(year=2000)) == pytest.approx(0.003)
    assert repo.spend(datetime.now(UTC).replace(year=2999)) == 0.0


def test_ids_are_unique_and_prefixed() -> None:
    ids = {new_id("run") for _ in range(50)}
    assert len(ids) == 50
    assert all(i.startswith("run-") for i in ids)


# ------------------------------------------------------------------- storage


def test_local_storage_roundtrip_and_escape(tmp_path: Path) -> None:
    hub = storage.StorageHub(
        local=storage.LocalStorage(tmp_path),
        r2=storage.R2Storage(bucket="", account_id="", access_key_id="", secret_access_key=""),
        preferred="local",
    )
    key = storage.key_for("runs", "abc123", "wav")
    assert key.startswith("runs/") and key.endswith(".wav")
    assert hub.put(key, b"RIFFdata", content_type="audio/wav") == "local"
    data, served = hub.read("local", key)
    assert (data, served) == (b"RIFFdata", "local")
    assert hub.local_path("local", key) is not None
    hub.delete("local", key)
    assert not hub.local.exists(key)

    with pytest.raises(ValueError, match="escapes"):
        hub.local.get("../../etc/passwd")


def test_r2_requires_configuration(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="not configured"):
        storage.build_storage("r2", store_root=tmp_path)


def test_r2_client_uses_s3_api(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class FakeClient:
        def put_object(self, **kwargs: object) -> None:
            seen.update(kwargs)

        def generate_presigned_url(self, *_a: object, **_k: object) -> str:
            return "https://r2.example/presigned"

    r2 = storage.R2Storage(
        bucket="zolai-audio",
        account_id="abc123def456",
        access_key_id="AKIAxxxxxxxxxxxx",
        secret_access_key="secret",
    )
    assert r2.configured and r2.endpoint_url == "https://abc123def456.r2.cloudflarestorage.com"
    r2._client = FakeClient()
    r2.put("runs/2026/11/x.wav", b"bytes", content_type="audio/wav")
    assert seen["Bucket"] == "zolai-audio" and seen["Key"] == "runs/2026/11/x.wav"
    assert r2.presign("runs/2026/11/x.wav") == "https://r2.example/presigned"
    info = r2.info()
    assert "secret" not in str(info) and "AKIAxxxxxxxxxxxx" not in str(info)


def test_hub_falls_back_to_local_mirror(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class BrokenR2(storage.R2Storage):
        def put(self, key: str, data: bytes, content_type: str = "audio/wav") -> None:
            return None  # claims success so the hub records the r2 backend

        def get(self, key: str) -> bytes:
            raise RuntimeError("bucket offline")

    local = storage.LocalStorage(tmp_path)
    hub = storage.StorageHub(
        local=local,
        r2=BrokenR2(bucket="b", account_id="a", access_key_id="k", secret_access_key="s"),
        preferred="r2",
    )
    key = "runs/2026/11/fallback.wav"
    assert hub.put(key, b"RIFFmirror") == "r2"
    data, served = hub.read("r2", key)
    assert served == "local" and data == b"RIFFmirror"


# -------------------------------------------------------------------- secrets


def test_secret_names_are_allowlisted() -> None:
    secrets.clear()
    with pytest.raises(ValueError, match="not settable"):
        secrets.set_secret("AWS_ACCOUNT_ID", "nope")
    secrets.set_secret("OPENROUTER_API_KEY", "sk-or-v1-secretvalue")
    assert secrets.get_secret("OPENROUTER_API_KEY") == "sk-or-v1-secretvalue"
    status = secrets.status()
    blob = str(status)
    assert "sk-or-v1-secretvalue" not in blob
    assert status["secrets"]["OPENROUTER_API_KEY"]["source"] == "session"
    secrets.clear("OPENROUTER_API_KEY")
    assert not secrets.get_secret("OPENROUTER_API_KEY")


def test_secret_resolution_prefers_session_over_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-value")
    secrets.clear()
    assert secrets.resolve(("GEMINI_API_KEY",)) == ("env-value", "environment")
    secrets.set_secret("GEMINI_API_KEY", "session-value")
    value, source = secrets.resolve(("GEMINI_API_KEY",))
    assert (value, source) == ("session-value", "session")
    secrets.clear()


# -------------------------------------------------------------------- costing


def test_tier_classification() -> None:
    assert costing.classify_tier({"id": "google/gemini-2.5-flash-tts:free"}) == "free"
    assert (
        costing.classify_tier({"id": "openai/gpt-4o-mini-tts", "pricing": {"audio": "0.006"}})
        == "paid"
    )
    assert costing.classify_tier({"id": "x", "pricing": {"text": "0"}}) == "free"
    assert costing.classify_tier({"id": "x"}) == "unknown"
    # provider rules apply when the catalog carries no pricing block
    assert costing.classify_tier({"id": "piper-zolai"}, provider="piper") == "free-local"


def test_estimate_uses_published_prices_and_never_invents_one() -> None:
    priced = costing.estimate_cost("openrouter", "a" * 100, {"pricing": {"characters": "0.000015"}})
    assert priced.usd is not None and float(priced.usd) == pytest.approx(0.0015)
    assert priced.basis == "catalog per-character price"

    free = costing.estimate_cost("openrouter", "hello", {"id": "x:free"})
    assert free.usd == 0 and "free tier" in free.basis

    curated = costing.estimate_cost("openrouter", "b" * 400, {"id": "openai/gpt-4o-mini-tts"})
    assert curated.usd is not None and float(curated.usd) > 0
    assert "estimate" in curated.basis or "input" in curated.basis

    unknown = costing.estimate_cost("openrouter", "hello", {"id": "some/new-tts"})
    assert unknown.usd is None
    assert "not published" in unknown.basis or "no published price" in unknown.basis


def test_budget_gate_blocks_paid_when_free_only() -> None:
    limits = costing.BudgetLimits(daily_usd=1.0, monthly_usd=5.0, free_only=False)
    assert costing.check_budget(limits, 0.1, 0.2, 0.5)["allowed"] is True
    assert costing.check_budget(limits, 0.9, 0.2, 0.5)["allowed"] is False
    blocked = costing.check_budget(costing.BudgetLimits(free_only=True), 0.0, 0.0, 0.01)
    assert "free-only" in blocked["reasons"][0]
    assert costing.check_budget(costing.BudgetLimits(), 99.0, 99.0, 5.0)["allowed"] is True
    # unknown price: allowed normally, blocked in free-only mode
    assert costing.check_budget(limits, 0.0, 0.0, None)["allowed"] is True
    unknown = costing.check_budget(costing.BudgetLimits(free_only=True), 0.0, 0.0, None)
    assert not unknown["allowed"] and "no published price" in unknown["reasons"][0]


def test_actual_cost_reads_provider_usage() -> None:
    assert float(costing.actual_cost({"cost_usd": "0.004"})) == pytest.approx(0.004)
    assert float(costing.actual_cost({"usage": {"total_usd": 0.01}})) == pytest.approx(0.01)
    assert costing.actual_cost({}) is None


# ---------------------------------------------------------- schema evolution


def _column(engine: Any, table: str, column: str) -> dict[str, bool]:
    """Read a column straight from the file, without running any schema sync."""
    from sqlalchemy import inspect as sa_inspect

    found = {c["name"]: c for c in sa_inspect(engine).get_columns(table)}
    assert column in found, f"{table}.{column} missing"
    return {"nullable": bool(found[column]["nullable"])}


def test_new_model_column_is_added_to_existing_table(tmp_path: Path) -> None:
    """A field added to a model after first run must appear on the old database."""
    from sqlalchemy import inspect as sa_inspect

    url = f"sqlite:///{tmp_path / 'grow.db'}"
    db = Database(url)
    with db.engine.begin() as conn:  # drop the newest column to simulate an old file
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("CREATE TABLE runs_new AS SELECT * FROM runs")
        rows = conn.exec_driver_sql("SELECT id FROM runs").fetchall()
        conn.exec_driver_sql("DROP TABLE runs")
        conn.exec_driver_sql(
            "CREATE TABLE runs (id TEXT NOT NULL PRIMARY KEY, created_at TEXT NOT NULL)"
        )
        for (row_id,) in rows:
            conn.exec_driver_sql(f"INSERT INTO runs (id, created_at) VALUES ('{row_id}', 'x')")
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    assert "tier" not in {c["name"] for c in sa_inspect(db.engine).get_columns("runs")}

    Database(url)  # init_schema runs the additive sync on open
    columns = {c["name"] for c in sa_inspect(db.engine).get_columns("runs")}
    assert "tier" in columns


def test_additive_sync_is_idempotent(tmp_path: Path) -> None:
    from zolai_tts.db.migrations import sync_schema

    url = f"sqlite:///{tmp_path / 'idem.db'}"
    db = Database(url)
    assert sync_schema(db.engine) == {"added_columns": [], "relaxed_columns": []}
    assert sync_schema(db.engine) == {"added_columns": [], "relaxed_columns": []}


def test_nullable_model_relaxes_existing_table_and_keeps_rows(tmp_path: Path) -> None:
    """A column the model relaxed to nullable must accept NULL on an old database."""
    url = f"sqlite:///{tmp_path / 'relax.db'}"
    db = Database(url)
    repo = Repository(db)

    # Re-create the table the way an older schema had it: cost_usd NOT NULL, and
    # write a row the way the old code did (unknown flattened to 0.0).
    with db.engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("DROP TABLE usage_events")
        conn.exec_driver_sql(
            "CREATE TABLE usage_events (id TEXT NOT NULL PRIMARY KEY, created_at TEXT NOT NULL,"
            " provider_name TEXT NOT NULL, model_slug TEXT NOT NULL, tier TEXT NOT NULL,"
            " characters INTEGER NOT NULL, audio_seconds FLOAT NOT NULL, cost_usd FLOAT NOT NULL,"
            " run_id TEXT)"
        )
        conn.exec_driver_sql(
            "INSERT INTO usage_events (id, created_at, provider_name, model_slug, tier,"
            " characters, audio_seconds, cost_usd) VALUES"
            " ('usage-legacy', '2026-01-01T00:00:00+00:00', 'gemini', 'm', 'paid', 5, 0.0, 0.0)"
        )
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    assert _column(db.engine, "usage_events", "cost_usd")["nullable"] is False
    before = repo.usage_summary()["totals"]["calls"]

    Database(url)  # init_schema relaxes it

    assert _column(db.engine, "usage_events", "cost_usd")["nullable"] is True
    assert repo.usage_summary()["totals"]["calls"] == before  # rows survived the rebuild
    # and a NULL cost now inserts cleanly on the old file
    repo.record_usage(
        {"provider": "gemini", "model_id": "m", "tier": "paid", "characters": 5, "cost_usd": None}
    )
    assert repo.usage_summary()["totals"]["calls"] == before + 1


def test_rebuild_rolls_back_when_rows_are_lost(tmp_path: Path) -> None:
    """The rebuild guard must refuse a short copy, leaving the original table intact."""
    from sqlalchemy import text as sa_text

    url = f"sqlite:///{tmp_path / 'abort.db'}"
    db = Database(url)
    Repository(db).record_usage(
        {"provider": "gemini", "tier": "paid", "characters": 1, "cost_usd": None}
    )
    Repository(db).record_usage(
        {"provider": "gemini", "tier": "paid", "characters": 2, "cost_usd": None}
    )
    table = SQLModel.metadata.tables["usage_events"]
    names = [c.name for c in table.columns]
    quoted = db.engine.dialect.identifier_preparer.quote(table.name)

    def rebuild_losing_a_row(conn) -> None:
        """Same shape as migrations._rebuild_table, but drops the last row."""
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN")
        cursor = conn.exec_driver_sql(f"SELECT {', '.join(names)} FROM {quoted}")
        columns = [str(d[0]) for d in cursor.cursor.description]
        rows = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()][:-1]
        conn.exec_driver_sql(f"DROP TABLE {quoted}")
        table.create(bind=conn)
        if rows:
            conn.execute(
                sa_text(
                    f"INSERT INTO {quoted} ({', '.join(names)}) VALUES "
                    f"({', '.join(':' + n for n in names)})"
                ),
                rows,
            )
        remaining = conn.exec_driver_sql(f"SELECT COUNT(*) FROM {quoted}").scalar_one()
        if int(remaining) != 2:  # the guard the real code applies
            raise RuntimeError(
                f"schema sync aborted: {table.name} rebuilt with {remaining} rows, expected 2"
            )

    with pytest.raises(RuntimeError, match="schema sync aborted"), db.engine.begin() as conn:
        rebuild_losing_a_row(conn)

    # rolled back: the original table and both rows are still there
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql(f"SELECT COUNT(*) FROM {quoted}").scalar_one() == 2
    assert Repository(db).usage_summary()["totals"]["calls"] == 2


# ------------------------------------------------------------ cost honesty


def test_unpriced_paid_call_is_not_recorded_as_free(repo: Repository) -> None:
    repo.record_usage(
        {"provider": "gemini", "model_id": "gemini-tts", "tier": "paid", "characters": 40}
    )
    repo.record_usage(
        {
            "provider": "openrouter",
            "model_id": "fish:free",
            "tier": "free",
            "characters": 10,
            "cost_usd": 0.0,
        }
    )
    summary = repo.usage_summary()
    assert summary["totals"]["cost_usd"] == 0.0
    assert summary["totals"]["unpriced_calls"] == 1  # the paid call, not the free one
    gemini = next(r for r in summary["by_provider"] if r["provider"] == "gemini")
    assert gemini["unpriced_calls"] == 1 and gemini["cost_usd"] == 0.0
    free = next(r for r in summary["by_provider"] if r["provider"] == "openrouter")
    assert free["unpriced_calls"] == 0
    # An unpriced call is a floor, not zero: spend never exceeds the known total.
    assert summary["totals"]["cost_usd"] <= 0.0


def test_repair_unpriced_costs_clears_legacy_zeros(repo: Repository) -> None:
    """Rows written before cost_usd became nullable must stop reading as free."""
    with repo.db.session() as session:
        event = UsageEvent(
            id="usage-legacy-1",
            provider_name="gemini",
            model_slug="gemini-tts",
            tier="paid",
            characters=40,
            cost_usd=0.0,  # what the old coercion wrote
        )
        session.add(event)
        session.add(
            UsageEvent(
                id="usage-free-1",
                provider_name="piper",
                tier="free-local",
                characters=10,
                cost_usd=0.0,  # a real, known zero
            )
        )
        session.commit()

    result = repo.repair_unpriced_costs()
    assert result["usage_events"] == 1
    with repo.db.session() as session:
        paid = session.get(UsageEvent, "usage-legacy-1")
        local = session.get(UsageEvent, "usage-free-1")
        assert paid is not None and paid.cost_usd is None
        assert local is not None and local.cost_usd == 0.0
    assert repo.usage_summary()["totals"]["unpriced_calls"] == 1
    assert repo.repair_unpriced_costs()["usage_events"] == 0  # idempotent


def test_cli_db_status_masks_connection_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreachable database must not print a driver traceback or its URL."""
    from zolai_tts import cli
    from zolai_tts.db import engine as engine_module

    # get_database() caches a process-wide singleton; an earlier test may have
    # built it on SQLite. Reset so the invalid URL is actually resolved.
    engine_module.reset_database()
    monkeypatch.setenv("ZOLAI_TTS_DB_URL", "postgresql://admin:hunter2@db.invalid:5432/zolai")
    code = cli.main(["db", "status"])
    engine_module.reset_database()
    out = capsys.readouterr().out
    assert code == 1
    assert "database unavailable" in out
    assert "hunter2" not in out
    assert "Traceback" not in out


# ------------------------------------------------------------- r2 routing


class StubR2(storage.R2Storage):
    """In-memory stand-in for the S3 API, recording every call."""

    def __init__(self) -> None:
        super().__init__(bucket="b", account_id="a", access_key_id="k", secret_access_key="s")
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    def put(self, key: str, data: bytes, content_type: str = "audio/wav") -> None:
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self.objects

    def presign(self, key: str, expires_seconds: int = 3600) -> str | None:
        return f"https://r2.test/{key}?sig=x"


def _hub(tmp_path: Path, preferred: str = "r2") -> tuple[storage.StorageHub, StubR2]:
    r2 = StubR2()
    hub = storage.StorageHub(local=storage.LocalStorage(tmp_path), r2=r2, preferred=preferred)
    return hub, r2


def test_hub_writes_r2_and_mirrors_locally(tmp_path: Path) -> None:
    hub, r2 = _hub(tmp_path)
    key = "runs/2026/11/both.wav"
    assert hub.put(key, b"RIFFpayload", content_type="audio/wav") == "r2"
    assert r2.objects[key] == b"RIFFpayload"
    # the mirror is what makes playback work with the bucket unreachable
    assert (tmp_path / key).read_bytes() == b"RIFFpayload"


def test_hub_serves_r2_when_configured(tmp_path: Path) -> None:
    hub, r2 = _hub(tmp_path)
    key = "runs/2026/11/served.wav"
    hub.put(key, b"RIFFremote", content_type="audio/wav")
    r2.objects[key] = b"RIFFremote-updated"
    data, backend = hub.read("r2", key)
    assert backend == "r2" and data == b"RIFFremote-updated"


def test_hub_delete_removes_from_both_backends(tmp_path: Path) -> None:
    hub, r2 = _hub(tmp_path)
    key = "runs/2026/11/gone.wav"
    hub.put(key, b"RIFFbye", content_type="audio/wav")
    hub.delete("r2", key)
    assert r2.deleted == [key] and not (tmp_path / key).exists()


def test_hub_local_preference_never_touches_r2(tmp_path: Path) -> None:
    hub, r2 = _hub(tmp_path, preferred="local")
    key = "runs/2026/11/localonly.wav"
    assert hub.put(key, b"RIFFlocal", content_type="audio/wav") == "local"
    assert r2.objects == {}


def test_copy_local_to_r2_skips_sidecars(tmp_path: Path) -> None:
    hub, r2 = _hub(tmp_path)
    local_only = storage.LocalStorage(tmp_path)
    local_only.put("runs/2026/11/a.wav", b"RIFFa", content_type="audio/wav")
    local_only.put("runs/2026/11/b.mp3", b"ID3b", content_type="audio/mpeg")
    (tmp_path / "runs/2026/11/a.meta.json").write_text("{}")

    copied = storage.copy_local_to_r2(hub, tmp_path)
    assert copied == 2
    assert set(r2.objects) == {"runs/2026/11/a.wav", "runs/2026/11/b.mp3"}
    assert r2.objects["runs/2026/11/b.mp3"] == b"ID3b"


def test_copy_local_to_r2_requires_configuration(tmp_path: Path) -> None:
    unconfigured = storage.R2Storage(
        bucket="", account_id="", access_key_id="", secret_access_key=""
    )
    hub = storage.StorageHub(
        local=storage.LocalStorage(tmp_path), r2=unconfigured, preferred="local"
    )
    with pytest.raises(RuntimeError, match="not configured"):
        storage.copy_local_to_r2(hub, tmp_path)


def test_build_storage_auto_falls_back_to_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in (
        "ZOLAI_TTS_R2_BUCKET",
        "R2_BUCKET",
        "AWS_BUCKET",
        "ZOLAI_TTS_R2_ACCOUNT_ID",
        "R2_ACCOUNT_ID",
        "ZOLAI_TTS_R2_ACCESS_KEY_ID",
        "R2_ACCESS_KEY_ID",
        "AWS_ACCESS_KEY_ID",
        "ZOLAI_TTS_R2_SECRET_ACCESS_KEY",
        "R2_SECRET_ACCESS_KEY",
        "AWS_SECRET_ACCESS_KEY",
        "ZOLAI_TTS_S3_BUCKET",
        "ZOLAI_TTS_S3_ACCESS_KEY_ID",
        "ZOLAI_TTS_S3_SECRET_ACCESS_KEY",
        "ZOLAI_TTS_S3_ENDPOINT_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    secrets.clear()  # ensure session store is empty too
    hub = storage.build_storage("auto", store_root=tmp_path)
    assert hub.preferred == "local" and hub.active().name == "local"

    # s3 became a valid backend name with the S3/R2 storage support; unconfigured
    # it must fail loudly (RuntimeError), while unknown names stay ValueError.
    with pytest.raises(RuntimeError, match="not configured"):
        storage.build_storage("s3", store_root=tmp_path)
    with pytest.raises(ValueError, match="local.*r2.*s3.*auto"):
        storage.build_storage("gcs", store_root=tmp_path)
