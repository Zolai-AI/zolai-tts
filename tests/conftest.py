"""Shared test fixtures.

Autouse env isolation: entry points (cli.main, server.main) call
``zolai_tts.env.ensure_loaded()``, which reads the developer's real ``.env``
into ``os.environ``. Without this fixture, a test that invokes the CLI can
leak ``ZOLAI_TTS_*`` values into every later test in the same process.

The same applies to the in-memory session secret store: it is process-global
and must be cleared between tests to avoid cross-test leakage.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _restore_environment():
    saved = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(autouse=True)
def _clear_session_secrets():
    from zolai_tts import secrets

    secrets.clear()
    yield
    secrets.clear()
