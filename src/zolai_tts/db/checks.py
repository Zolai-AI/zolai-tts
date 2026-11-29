"""Read-only compatibility checks between the studio store and zolai-core.

The studio keeps its own tables (runs, recordings, contributions, reviews,
usage_events, settings, providers, models, voices). zolai-core owns the shared
platform store — including ``tts_voices`` / ``tts_generations`` (the TTS registry)
and ``data_audit_log`` — and may live in the *same* SQLite file
(``$ZOLAI_WORKSPACE/data/zolai.db``) or a different one.

These checks run at ``setup db`` time and never write. They answer two
questions:

1. Does the studio store contain tables that belong to core's *builder* schema
   (``entries``, ``stems``, ``pos_gold``, ``entries_enhanced``)? Those must never
   be created here — builders must target a scratch DB (workspace AGENTS.md,
   "Builders must not target the shared database").
2. Is the registry (``tts_voices`` / ``tts_generations``) reachable, so voice
   resolution and generation logging can find their tables?

A mismatch raises :class:`CoreCompatError` with an actionable message.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

#: Tables zolai-datasets / dictionary builders create. If they show up in the
#: studio store, a builder was pointed at the wrong database.
BUILDER_TABLES = frozenset({"entries", "stems", "pos_gold", "entries_enhanced", "gloss"})

#: Registry tables zolai-core owns (``create_tts_tables`` in core migrations).
REGISTRY_TABLES = frozenset({"tts_voices", "tts_generations"})

#: Expected columns of the registry voice table (mirrors core's DDL exactly).
VOICE_COLUMNS = frozenset(
    {
        "id",
        "voice_key",
        "provider",
        "provider_voice_id",
        "style_default",
        "is_active",
        "legal_status",
        "legal_notes",
        "created_at",
        "updated_at",
    }
)

GENERATION_COLUMNS = frozenset(
    {
        "id",
        "voice_id",
        "batch_id",
        "input_sha256",
        "source_ref",
        "model",
        "api_version",
        "style",
        "manifest_path",
        "created_at",
    }
)


class CoreCompatError(RuntimeError):
    """The studio store is incompatible with zolai-core's expectations."""


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(r[0]) for r in rows}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()  # noqa: S608 (identifier from a fixed set)
    return {str(r[1]) for r in rows}


def assert_core_data_compat(
    db_path: str | Path, *, require_registry: bool = False
) -> dict[str, object]:
    """Validate the studio database against core's conventions (read-only).

    ``require_registry`` additionally demands the TTS registry tables exist —
    use it when a shared store is expected to already be migrated.

    Returns a small report dict: ``{"path", "tables", "registry", "warnings"}``.
    Raises :class:`CoreCompatError` on hard incompatibilities.
    """
    path = Path(db_path)
    if not path.exists():
        raise CoreCompatError(f"database not found: {path}")

    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        found = _tables(conn)
        builder = found & BUILDER_TABLES
        if builder:
            raise CoreCompatError(
                f"builder tables present in the studio store: {sorted(builder)}. "
                "A dictionary/builder script rebuilt its schema inside this file. "
                "Point builders at a scratch DB (db_path('dictionary/db/…')) — "
                "this store is owned by zolai-core/zolai-tts."
            )

        registry = found & REGISTRY_TABLES
        warnings: list[str] = []
        if require_registry and registry != REGISTRY_TABLES:
            missing = sorted(REGISTRY_TABLES - registry)
            raise CoreCompatError(
                f"registry tables missing: {missing}. Run core's migrations "
                "(create_tts_tables) against this store, or unset "
                "ZOLAI_DB_PATH to keep voice resolution API-only."
            )
        if registry:
            for table, expected in (
                ("tts_voices", VOICE_COLUMNS),
                ("tts_generations", GENERATION_COLUMNS),
            ):
                if table not in found:
                    continue
                cols = _columns(conn, table)
                missing = sorted(expected - cols)
                if missing:
                    raise CoreCompatError(
                        f"registry table {table!r} is missing core columns: {missing}. "
                        "Run core's create_tts_tables/apply-migrations before publishing."
                    )
        elif require_registry is False:
            warnings.append(
                "TTS registry tables not present in this store — voice resolution "
                "falls back to the core API only (set ZOLAI_DB_PATH to a migrated "
                "store for offline)."
            )

        return {
            "path": str(path),
            "tables": sorted(found),
            "registry": sorted(registry),
            "warnings": warnings,
        }
    finally:
        conn.close()
