"""Engine + session factory. Dialect is configuration, not code.

Resolution order for the database URL:
  1. explicit argument
  2. `ZOLAI_TTS_DB_URL` (canonical; accepts sqlite:/// or postgresql+psycopg://)
  3. `DATABASE_URL` (hosting convention, same formats)
  4. `<store_dir>/studio.db` as `sqlite:///…`

Extra dialect notes:
  * SQLite gets WAL + a busy timeout so the studio's concurrent requests from
    the browser don't hit "database is locked".
  * PostgreSQL gets a sized connection pool.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel

from . import models  # noqa: F401  (registers tables on SQLModel.metadata)


def _safe(url: str) -> str:
    """Strip credentials from a URL before it reaches a message or log."""
    if "://" not in url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    _, host = rest.split("@", 1)
    return f"{scheme}://***@{host}"


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def default_sqlite_url() -> str:
    from zolai_tts.paths import store_dir

    return f"sqlite:///{store_dir() / 'studio.db'}"


def resolve_database_url(url: str | None = None) -> str:
    candidate = (url or _env("ZOLAI_TTS_DB_URL") or _env("DATABASE_URL") or "").strip()
    if not candidate:
        return default_sqlite_url()
    if candidate.startswith("postgres://"):
        # Heroku/Supabase style URLs need the psycopg dialect.
        candidate = candidate.replace("postgres://", "postgresql+psycopg://", 1)
    if candidate.startswith("postgresql://"):
        candidate = candidate.replace("postgresql://", "postgresql+psycopg://", 1)
    if candidate.startswith("sqlite:///") or candidate.startswith("postgresql"):
        return candidate
    if candidate.endswith(".db") or candidate.startswith("/"):
        return f"sqlite:///{candidate}"
    raise ValueError(f"Unsupported database URL {candidate!r} (use sqlite:/// or postgresql://).")


def dialect_of(url: str) -> str:
    if url.startswith("postgresql"):
        return "postgresql"
    if url.startswith("sqlite"):
        return "sqlite"
    return "unknown"


def build_engine(url: str) -> Engine:
    dialect = dialect_of(url)
    kwargs: dict[str, Any] = {"future": True, "pool_pre_ping": True}
    if dialect == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
    elif dialect == "postgresql":
        kwargs.update({"pool_size": 5, "max_overflow": 10, "pool_timeout": 20})
    engine = create_engine(url, **kwargs)

    if dialect == "sqlite":

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(
            dbapi_connection: Any, _record: Any
        ) -> None:  # pragma: no cover - driver hook
            # pysqlite implicitly commits before DDL, which would make a schema
            # sync's DROP/CREATE pair non-rollbackable. Taking the driver out of
            # implicit-transaction mode and issuing BEGIN ourselves makes SQLite
            # DDL transactional, the same guarantee PostgreSQL already gives.
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()


    return engine


class Database:
    """Engine holder with schema bootstrap and a session context manager."""

    def __init__(self, url: str | None = None, *, create: bool | None = None) -> None:
        self.url = resolve_database_url(url)
        self.dialect = dialect_of(self.url)
        try:
            self.engine = build_engine(self.url)
        except ModuleNotFoundError as exc:  # driver extra not installed
            extra = "postgres" if self.dialect == "postgresql" else self.dialect
            raise RuntimeError(
                f"Database dialect {self.dialect!r} needs the `{extra}` extra: "
                f"uv sync --extra {extra} (missing module: {exc.name})"
            ) from exc
        should_create = True if create is None else create
        if should_create and os.getenv("ZOLAI_TTS_DB_AUTO_CREATE", "1") != "0":
            try:
                self.init_schema()
            except OperationalError as exc:
                raise RuntimeError(
                    f"Cannot reach the {self.dialect} database ({_safe(self.url)}): {exc}"
                ) from exc

    def init_schema(self) -> None:
        """Create missing tables, then add columns missing from existing ones.

        ``create_all`` is create-only, so a model field added after the first run
        would silently 500 every query. ``sync_schema`` then applies the changes
        that matter to this studio — new columns, and columns the model relaxed
        to nullable — additively, and rolls back if a step cannot be verified.
        """
        SQLModel.metadata.create_all(self.engine)
        from .migrations import sync_schema

        sync_schema(self.engine)
        self._created = True

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Yield a Session, retrying on transient SQLite lock errors.

        SQLite allows one writer at a time. With WAL and busy_timeout,
        writers normally wait for each other. Under heavy concurrency a commit
        can still surface "database is locked"; retry before giving up so the
        studio stays responsive instead of 502ing.
        """
        last_exc = None
        for attempt in range(5):
            try:
                with Session(self.engine) as session:
                    yield session
                    return
            except OperationalError as exc:
                last_exc = exc
                if "database is locked" not in str(exc):
                    raise
                if attempt < 4:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise
        raise last_exc

    def info(self) -> dict[str, Any]:
        """Non-secret connection summary (credentials always masked)."""
        return {
            "dialect": self.dialect,
            "url": _safe(self.url),
            "sqlite_path": self.url[len("sqlite:///") :]
            if self.url.startswith("sqlite:///")
            else None,
        }

    def dispose(self) -> None:
        self.engine.dispose()


_DEFAULT: Database | None = None


def get_database(url: str | None = None) -> Database:
    """Process-wide handle (lazy). Tests pass an explicit URL."""
    global _DEFAULT
    if url is not None:
        return Database(url)
    if _DEFAULT is None:
        _DEFAULT = Database()
    return _DEFAULT


def reset_database() -> None:
    global _DEFAULT
    if _DEFAULT is not None:
        _DEFAULT.dispose()
    _DEFAULT = None


def store_dir_for_db() -> Path:
    from zolai_tts.paths import store_dir

    return store_dir()
