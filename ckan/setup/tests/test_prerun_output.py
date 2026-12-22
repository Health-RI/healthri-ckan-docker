# SPDX-FileCopyrightText: 2026 Stichting Health-RI
#
# SPDX-License-Identifier: AGPL-3.0-only

"""
prerun.py must never print the database URL or its password, not on success and not when a command fails.
The test runs without a database: subprocess and psycopg2 are replaced.

    PYTHONPATH=src/ckanext-userportal uv run --no-project --with pytest --with psycopg2-binary \
        python -m pytest -p no:cacheprovider ckan/setup/tests

(not "python -I": isolated mode ignores PYTHONPATH)
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

psycopg2 = pytest.importorskip("psycopg2")
pytest.importorskip("ckanext.gdi_userportal.observability.redaction", reason="needs ckanext-userportal on PYTHONPATH")

CANARY = "Canary-Db-Pass-5d1e"
URL = "postgresql://ckan_default:%s@db:5432/ckan_default" % CANARY
PRERUN = Path(__file__).resolve().parents[1] / "prerun.py"


@pytest.fixture
def prerun(monkeypatch):
    monkeypatch.setenv("CKAN_SQLALCHEMY_URL", URL)
    spec = importlib.util.spec_from_file_location("prerun_under_test", PRERUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    return module


def test_update_database_success_prints_no_url(prerun, monkeypatch, capsys):
    monkeypatch.setattr(prerun.subprocess, "check_output", lambda cmd, **kw: b"")
    prerun.update_database()
    out = capsys.readouterr().out
    assert CANARY not in out
    assert "postgresql://" not in out


def test_update_database_failure_prints_no_url(prerun, monkeypatch, capsys):
    def fail(cmd, **kw):
        raise subprocess.CalledProcessError(1, cmd, output=b"boom " + URL.encode())

    monkeypatch.setattr(prerun.subprocess, "check_output", fail)
    with pytest.raises(SystemExit):
        prerun.update_database()
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err
    assert "postgresql://" not in captured.out + captured.err


def test_connection_error_text_is_redacted(prerun, monkeypatch, capsys):
    def refuse(conn_str):
        raise psycopg2.OperationalError("could not connect using %s" % conn_str)

    monkeypatch.setattr(prerun.psycopg2, "connect", refuse)
    with pytest.raises(SystemExit):
        prerun.check_db_connection(URL, retry=1)
    out = capsys.readouterr().out
    assert CANARY not in out
    assert "postgresql://***:***@db:5432/ckan_default" in out


def test_the_script_has_no_print_of_the_url():
    source = PRERUN.read_text(encoding="utf-8")
    assert "print(sqlalchemy_url)" not in source
    assert "CKAN_SQLALCHEMY_URL" not in [line.strip() for line in source.splitlines() if line.strip().startswith("print(")]


def test_db_revision_reads_the_real_version_output(prerun, monkeypatch):
    # The format of ckan/cli/db.py `version`: click.secho("Current DB version: {}")
    for output, expected in (
        (b"Current DB version: 178\n", "178"),
        (b"\x1b[1m\x1b[32mCurrent DB version: 42\x1b[0m\n", "42"),
        (b"Current DB version: 1a2b3c4d5e\n", "1a2b3c4d5e"),
        (b"Current DB version: 0\n", "0"),
    ):
        monkeypatch.setattr(prerun.subprocess, "check_output", lambda cmd, output=output, **kw: output)
        assert prerun.db_revision([]) == expected


def test_db_revision_is_none_without_the_line(prerun, monkeypatch):
    monkeypatch.setattr(prerun.subprocess, "check_output", lambda cmd, **kw: b"Traceback ... no line here\n")
    assert prerun.db_revision(["-p", "harvest"]) is None

    def fail(cmd, **kw):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(prerun.subprocess, "check_output", fail)
    assert prerun.db_revision([]) is None
