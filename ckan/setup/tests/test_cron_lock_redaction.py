# SPDX-FileCopyrightText: 2026 Stichting Health-RI
#
# SPDX-License-Identifier: AGPL-3.0-only

"""The Redis error text of cron_lock.py must not carry a password. Needs the redis package only."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("redis")

CANARY = "Canary-Redis-9e2d"
SCRIPT = Path(__file__).resolve().parents[1] / "cron_lock.py"


def _module():
    spec = importlib.util.spec_from_file_location("cron_lock_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_redis_url_password_is_replaced():
    text = _module().redact("Error connecting to redis://:%s@redis.internal:6379/0" % CANARY)
    assert CANARY not in text
    assert "redis://***:***@redis.internal:6379/0" in text


def test_password_key_value_is_replaced():
    text = _module().redact("AUTH failed, password=%s" % CANARY)
    assert CANARY not in text


def test_ordinary_error_text_is_unchanged():
    message = "Timeout connecting to server (redis.internal:6379)"
    assert _module().redact(message) == message
