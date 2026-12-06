"""Write path to zolai-core's TTS registry (``tts_voices`` / ``tts_generations``).

Core's HTTP surface is deliberately **read-only** (see ``zolai/api/tts.py``):
the publish gate lives in this package, and the write path is direct against
the shared database — the same store zolai-core reads (SQLite by default at
``$ZOLAI_WORKSPACE/data/zolai.db`` or wherever ``ZOLAI_DB_PATH``/``ZOLAI_TTS_DB_URL``
points; Postgres when ``ZOLAI_POSTGRES_URL``/``ZOLAI_PG_URL`` is set).

Contract (mirrors core's ``create_tts_tables`` + ``bulk_upsert`` audit shape):

* ``tts_voices``     — upsert by ``voice_key``; ``legal_status`` defaults to
  ``unverified`` (the publish gate blocks that value on the read side);
* ``tts_generations`` — upsert by ``(batch_id, input_sha256)``; every row
  references a ``voice_id`` foreign key;
* every insert/update also appends a ``data_audit_log`` row exactly like core's
  ``bulk_upsert`` does (``field`` = ``bulk_upsert_insert`` /
  ``bulk_upsert_update``, ``reason`` = ``bulk_upsert:<user>``), so the trail is
  uniform whichever side wrote the row.

Timestamps are ISO-8601 UTC text (workspace standard — never ``CURRENT_TIMESTAMP``
or ``strftime`` in application SQL). Only ``substr``-free, placeholder-safe SQL
is used, and the same statements run on SQLite and Postgres.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

#: The only legal_status the publish gate (core read side) treats as publishable.
PUBLISHABLE = "verified"

#: Identities used when this package writes audit rows.
AUDIT_USER = "zolai-tts"

_CREATE_VOICES = """
CREATE TABLE IF NOT EXISTS tts_voices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    voice_key TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL,
    provider_voice_id TEXT NOT NULL,
    style_default TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    legal_status TEXT NOT NULL DEFAULT 'unverified',
    legal_notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

_CREATE_GENERATIONS = """
CREATE TABLE IF NOT EXISTS tts_generations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    voice_id INTEGER NOT NULL REFERENCES tts_voices(id),
    batch_id TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    source_ref TEXT,
    model TEXT NOT NULL,
    api_version TEXT,
    style TEXT,
    manifest_path TEXT,
    created_at TEXT NOT NULL
)
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_tts_voices_provider ON tts_voices(provider)",
    "CREATE INDEX IF NOT EXISTS ix_tts_generations_batch ON tts_generations(batch_id)",
    "CREATE INDEX IF NOT EXISTS ix_tts_generations_voice ON tts_generations(voice_id)",
)

_CREATE_AUDIT = """
CREATE TABLE IF NOT EXISTS data_audit_log (
    id INTEGER PRIMARY KEY,
    table_name TEXT,
    row_id INTEGER,
    field TEXT,
    old_value TEXT,
    new_value TEXT,
    changed_at TEXT,
    reason TEXT
)
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "+00:00")


@dataclass
class RegistryWrite:
    """Counts produced by one registry write call."""

    inserted: int = 0
    updated: int = 0
    errors: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"inserted": self.inserted, "updated": self.updated, "errors": self.errors}


class RegistryError(RuntimeError):
    """The registry store is missing or unusable."""


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    if not path.exists():
        raise RegistryError(f"registry store not found: {path}")
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _audit(conn: sqlite3.Connection, *, table: str, row_id: int, field: str, reason: str) -> None:
    conn.execute(
        "INSERT INTO data_audit_log (table_name, row_id, field, changed_at, reason) "
        "VALUES (?, ?, ?, ?, ?)",
        (table, row_id, field, _now_iso(), f"bulk_upsert:{reason}"),
    )


def _upsert(
    conn: sqlite3.Connection,
    *,
    table: str,
    values: dict[str, Any],
    conflict_columns: tuple[str, ...],
) -> tuple[int, bool]:
    """Insert or update one row; return (row_id, was_update)."""
    cols = list(values)
    where = " AND ".join(f"{c} = ?" for c in conflict_columns)
    row = conn.execute(
        f"SELECT id FROM {table} WHERE {where}", [values[c] for c in conflict_columns]
    ).fetchone()  # noqa: S608
    now = _now_iso()
    if row is None:
        placeholders = ", ".join("?" for _ in cols)
        insert_sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"  # noqa: S608
        cur = conn.execute(insert_sql, [values[c] for c in cols])
        row_id = cur.lastrowid
        if row_id is None:  # driver without lastrowid support: re-read the row
            fetched = conn.execute(
                f"SELECT id FROM {table} WHERE {where}", [values[c] for c in conflict_columns]
            ).fetchone()
            if fetched is None:
                raise RegistryError(f"insert into {table} produced no row id")
            row_id = fetched[0]
        new_id = int(row_id)
        _audit(conn, table=table, row_id=new_id, field="bulk_upsert_insert", reason=AUDIT_USER)
        return new_id, False
    updates = {k: v for k, v in values.items() if k not in conflict_columns and k != "id"}
    if table == "tts_voices":
        updates["updated_at"] = now
    set_sql = ", ".join(f"{k} = ?" for k in updates)
    conn.execute(f"UPDATE {table} SET {set_sql} WHERE id = ?", [*updates.values(), row["id"]])  # noqa: S608
    _audit(conn, table=table, row_id=int(row["id"]), field="bulk_upsert_update", reason=AUDIT_USER)
    return int(row["id"]), True


def ensure_tables(db_path: str | Path) -> None:
    """Create the registry tables + audit log if absent (idempotent, additive).

    Mirrors core's ``create_tts_tables`` DDL shape but with ISO-8601 text
    timestamps supplied by the caller (workspace standard). Existing tables and
    rows are never touched.
    """
    conn = _connect(db_path)
    try:
        conn.executescript(_CREATE_VOICES)
        conn.executescript(_CREATE_GENERATIONS)
        for stmt in _INDEXES:
            conn.execute(stmt)
        conn.executescript(_CREATE_AUDIT)
        conn.commit()
    finally:
        conn.close()


def register_voice(
    db_path: str | Path,
    *,
    voice_key: str,
    provider: str,
    provider_voice_id: str,
    style_default: str | None = None,
    is_active: bool = True,
    legal_status: str = "unverified",
    legal_notes: str | None = None,
) -> dict[str, Any]:
    """Upsert one voice into ``tts_voices`` (conflict: ``voice_key``).

    Returns the stored row as a dict (plain scalars, like core's read shape).
    """
    key = (voice_key or "").strip()
    if not key:
        raise ValueError("voice_key is required")
    if not (provider or "").strip() or not (provider_voice_id or "").strip():
        raise ValueError("provider and provider_voice_id are required")
    now = _now_iso()
    conn = _connect(db_path)
    try:
        row_id, updated = _upsert(
            conn,
            table="tts_voices",
            values={
                "voice_key": key,
                "provider": provider.strip(),
                "provider_voice_id": provider_voice_id.strip(),
                "style_default": (style_default or "").strip() or None,
                "is_active": 1 if is_active else 0,
                "legal_status": (legal_status or "unverified").strip(),
                "legal_notes": (legal_notes or "").strip() or None,
                "created_at": now,
                "updated_at": now,
            },
            conflict_columns=("voice_key",),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM tts_voices WHERE id = ?", (row_id,)).fetchone()
        payload = dict(row)
        payload["created"] = not updated
        return payload
    finally:
        conn.close()


def log_generation(
    db_path: str | Path,
    *,
    voice_key: str,
    batch_id: str,
    model: str,
    items: list[dict[str, Any]],
    source_ref: str | None = None,
    api_version: str | None = None,
    style: str | None = None,
    manifest_path: str | Path | None = None,
) -> RegistryWrite:
    """Write generation rows for one batch (conflict: batch_id + input_sha256).

    ``items`` are manifest item dicts: ``{"id", "sha256", "style"?, "audio_path"?}``.
    Rows whose voice isn't registered are skipped with an error counted.
    """
    bid = (batch_id or "").strip()
    if not bid or not (model or "").strip():
        raise ValueError("batch_id and model are required")
    if not items:
        return RegistryWrite()
    conn = _connect(db_path)
    result = RegistryWrite()
    try:
        voice = conn.execute(
            "SELECT id, legal_status FROM tts_voices WHERE voice_key = ?",
            ((voice_key or "").strip(),),
        ).fetchone()
        if voice is None:
            raise RegistryError(
                f"voice {voice_key!r} is not registered in tts_voices; call register_voice() first"
            )
        voice_id = int(voice["id"])
        manifest = str(manifest_path) if manifest_path is not None else None
        for item in items:
            sha = str(item.get("sha256") or "").strip()
            if not sha:
                result.errors += 1
                continue
            now = _now_iso()
            _, updated = _upsert(
                conn,
                table="tts_generations",
                values={
                    "voice_id": voice_id,
                    "batch_id": bid,
                    "input_sha256": sha,
                    "source_ref": (source_ref or str(item.get("id") or "")).strip() or None,
                    "model": model.strip(),
                    "api_version": (api_version or "").strip() or None,
                    "style": (str(item.get("style") or "") or (style or "")).strip() or None,
                    "manifest_path": manifest,
                    "created_at": now,
                },
                conflict_columns=("batch_id", "input_sha256"),
            )
            if updated:
                result.updated += 1
            else:
                result.inserted += 1
        conn.commit()
        return result
    finally:
        conn.close()


def publish_manifest(
    db_path: str | Path,
    manifest: dict[str, Any],
    *,
    source_ref: str | None = None,
    provider_voice_id: str | None = None,
) -> dict[str, Any]:
    """Register the manifest's voice, then log its generations.

    The manifest (``zolai_tts.data.provenance``) is the tracked source of truth;
    ``owner``/``license``/``consent_ref`` stay there — the registry only mirrors
    what core's read side exposes (``legal_status`` included, so the publish gate
    keeps working). ``provider_voice_id`` comes from the resolved Voice (the
    manifest itself only carries the registry key).
    """
    voice_key = str(manifest.get("voice_key") or "").strip()
    provider = str(manifest.get("provider") or "").strip()
    model = str(manifest.get("model") or "").strip()
    batch_id = str(manifest.get("batch_id") or "").strip()
    items = manifest.get("items") or []
    if not (voice_key and provider and model and batch_id):
        raise RegistryError("manifest is missing voice_key/provider/model/batch_id")
    provider_voice_id = str(
        provider_voice_id or manifest.get("provider_voice_id") or voice_key
    ).strip()
    legal_status = str(manifest.get("legal_status") or "unverified").strip()
    voice_row = register_voice(
        db_path,
        voice_key=voice_key,
        provider=provider,
        provider_voice_id=provider_voice_id,
        legal_status=legal_status,
        legal_notes=json.dumps(
            {
                "manifest": (
                    manifest.get("manifest_path")
                    or manifest.get("input_path")
                    or manifest.get("input")
                ),
                "seed": manifest.get("seed"),
                "production_guarantee": manifest.get("production_guarantee"),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        if manifest.get("input_path") or manifest.get("input") or manifest.get("seed") is not None
        else None,
    )
    manifest_path = manifest.get("manifest_path") or manifest.get("manifest")
    write = log_generation(
        db_path,
        voice_key=voice_key,
        batch_id=batch_id,
        model=model,
        items=[
            {
                "id": item.get("id"),
                "sha256": item.get("sha256"),
                "style": item.get("style"),
            }
            for item in items
            if isinstance(item, dict)
        ],
        source_ref=source_ref or str(manifest.get("input_path") or manifest.get("input") or ""),
        api_version=str(manifest.get("api_version") or "") or None,
        style=None,
        manifest_path=manifest_path or None,
    )
    return {
        "voice_key": voice_key,
        "batch_id": batch_id,
        "provider": provider,
        "model": model,
        "legal_status": str(voice_row.get("legal_status") or legal_status),
        "publishable": str(voice_row.get("legal_status") or "").strip().lower() == PUBLISHABLE,
        "items": write.as_dict(),
    }


def registry_summary(db_path: str | Path) -> dict[str, Any]:
    """Counts for the studio UI (voice rows, active, verified, generations)."""
    conn = _connect(db_path)
    try:
        try:
            voices = conn.execute(
                "SELECT count(*) AS total, "
                "sum(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) AS active, "
                "sum(CASE WHEN legal_status = ? THEN 1 ELSE 0 END) AS verified "
                "FROM tts_voices",
                (PUBLISHABLE,),
            ).fetchone()
        except sqlite3.OperationalError:
            return {
                "ok": False,
                "error": "tts_voices table missing — run core migrations or zolai-tts core init",
            }
        try:
            gens = conn.execute(
                "SELECT count(*) AS total, count(DISTINCT batch_id) AS batches FROM tts_generations"
            ).fetchone()
        except sqlite3.OperationalError:
            gens = {"total": 0, "batches": 0}
        return {
            "ok": True,
            "voices": {
                "total": int(voices["total"] or 0),
                "active": int(voices["active"] or 0),
                "verified": int(voices["verified"] or 0),
            },
            "generations": {
                "total": int(gens["total"] or 0),
                "batches": int(gens["batches"] or 0),
            },
        }
    finally:
        conn.close()


def default_registry_db() -> str | None:
    """Resolve the shared core DB path for registry writes.

    Order: ``ZOLAI_DB_PATH`` env → the studio's own SQLite store (same engine
    resolution as the rest of the app). Returns ``None`` when the store is not
    a reachable SQLite file (API-only mode, or Postgres — core's read API covers
    those cases; direct registry writes need the file).
    """
    raw = (os.environ.get("ZOLAI_DB_PATH") or "").strip()
    if raw and Path(raw).exists():
        return raw
    from .db.engine import Database

    try:
        db = Database(create=False)
        if db.dialect != "sqlite":
            return None
        path = db.info().get("sqlite_path")
        if path and Path(path).exists():
            return str(path)
    except Exception:  # noqa: BLE001 - registry is best-effort; studio must keep running
        return None
    return None
