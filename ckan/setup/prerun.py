# SPDX-FileCopyrightText: 2006-2024 Open Knowledge Foundation and contributors
# SPDX-FileContributor: PNED G.I.E.
#
# SPDX-License-Identifier: AGPL-3.0-only

import logging
import os
import sys
import subprocess
import psycopg2
try:
    from urllib.request import urlopen
    from urllib.error import URLError
except ImportError:
    from urllib2 import urlopen
    from urllib2 import URLError

import time
import re
import json
from contextlib import contextmanager

# The extension is installed in the image (the profile generator and the Solr sync need it too), so these imports are
# not optional: a credential must never reach the output unredacted.
from ckanext.gdi_userportal.observability.events import log_event
from ckanext.gdi_userportal.observability.redaction import redact_text
from ckanext.gdi_userportal.observability.startup import startup_settings

ckan_ini = os.environ.get("CKAN_INI", "/srv/app/ckan.ini")


def say(*parts):
    """print() for this script: every line goes through the redaction of credentials (URLs, passwords, tokens)."""
    print(redact_text(" ".join(str(part) for part in parts)))

RETRY = 5

# The key of the Postgres advisory lock that serializes the setup of replicas that start together.
# Any fixed number works; every replica must use the same one.
PRERUN_LOCK_KEY = 7295001
PRERUN_LOCK_TIMEOUT = int(os.environ.get("PRERUN_LOCK_TIMEOUT", "600"))


@contextmanager
def prerun_lock(conn_str=None, key=PRERUN_LOCK_KEY, timeout=PRERUN_LOCK_TIMEOUT, poll=2):
    """
    Hold a Postgres advisory lock while the body runs, so that replicas starting together do not run
    `db init`, the migrations and the sysadmin creation at the same time. The others wait for it.

    The lock belongs to a session of its own and is released when that connection closes, so it is
    also released when this process dies. Waiting longer than `timeout` seconds stops the start: a
    replica that cannot get the lock must not set up the database unlocked. Without a database URL
    there is nothing to lock (the same case as `check_main_db_connection`).
    """
    conn_str = conn_str or os.environ.get("CKAN_SQLALCHEMY_URL")
    if not conn_str:
        say("[prerun] CKAN_SQLALCHEMY_URL not defined, not locking")
        yield
        return
    conn = psycopg2.connect(conn_str)
    conn.autocommit = True
    try:
        deadline = time.monotonic() + timeout
        announced = False
        with conn.cursor() as cur:
            while True:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (key,))
                if cur.fetchone()[0]:
                    break
                if time.monotonic() >= deadline:
                    say("[prerun] Another replica held the setup lock for more than {}s, not starting".format(timeout))
                    sys.exit(1)
                if not announced:
                    say("[prerun] Another replica is running the setup, waiting for it")
                    announced = True
                time.sleep(poll)
        say("[prerun] Got the setup lock")
        yield
    finally:
        conn.close()


def update_plugins():

    plugins = os.environ.get("CKAN__PLUGINS", "")
    say(("[prerun] Setting the following plugins in {}:".format(ckan_ini)))
    say(plugins)
    cmd = ["ckan", "config-tool", ckan_ini, "ckan.plugins = {}".format(plugins)]
    subprocess.check_output(cmd, stderr=subprocess.STDOUT)
    say("[prerun] Plugins set.")
    
    
def update_database():

    # The URL holds the database password: it is written to the ini and never printed (not even on failure).
    sqlalchemy_url = os.environ.get("CKAN_SQLALCHEMY_URL", "")
    say("[prerun] Setting the SqlAlchemy URL in {}".format(ckan_ini))
    cmd = [
        "ckan",
        "config-tool",
        ckan_ini,
        "sqlalchemy.url = {}".format(sqlalchemy_url),
    ]
    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError as e:
        # CalledProcessError.__str__ repeats the command, which holds the URL: report the exit status only
        say("[prerun] Setting the SqlAlchemy URL failed (exit code {0})".format(e.returncode))
        raise SystemExit(1)
    say("[prerun] SqlAlchemy URL set.")


def check_main_db_connection(retry=None):

    conn_str = os.environ.get("CKAN_SQLALCHEMY_URL")
    if not conn_str:
        say("[prerun] CKAN_SQLALCHEMY_URL not defined, not checking db")
        return
    return check_db_connection(conn_str, retry)


def check_db_connection(conn_str, retry=None):

    if retry is None:
        retry = RETRY
    elif retry == 0:
        say("[prerun] Giving up after {} tries...".format(RETRY))
        sys.exit(1)

    try:
        connection = psycopg2.connect(conn_str)

    except psycopg2.Error as e:
        say(str(e))
        say("[prerun] Unable to connect to the database, waiting...")
        time.sleep(10)
        check_db_connection(conn_str, retry=retry - 1)
    else:
        connection.close()


def check_solr_connection(retry=None):

    if retry is None:
        retry = RETRY
    elif retry == 0:
        say("[prerun] Giving up after {} tries...".format(RETRY))
        sys.exit(1)

    url = os.environ.get("CKAN_SOLR_URL", "")
    search_url = "{url}/schema/name?wt=json".format(url=url)

    try:
        connection = urlopen(search_url)
    except URLError as e:
        say(str(e))
        say("[prerun] Unable to connect to solr, waiting...")
        time.sleep(10)
        check_solr_connection(retry=retry - 1)
    else:
        conn_info = connection.read()
        schema_name = json.loads(conn_info)
        if 'ckan' in schema_name['name']:
            say('[prerun] Successfully connected to solr and CKAN schema loaded')
        else:
            say('[prerun] Successfully connected to solr, but CKAN schema not found')


# `ckan db version` (ckan/cli/db.py) prints "Current DB version: <ordinal>", styled with ANSI codes on a terminal.
DB_VERSION_LINE = re.compile(r"Current DB version:\s*(\S+)")
ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")


def db_revision(plugin_args):
    """The current revision of a CKAN database plugin, for the db.upgrade event. None when the command fails."""
    try:
        output = subprocess.check_output(["ckan", "-c", ckan_ini, "db", "version"] + plugin_args, stderr=subprocess.STDOUT)
    except (subprocess.CalledProcessError, OSError):
        return None
    match = DB_VERSION_LINE.search(ANSI_STYLE.sub("", output.decode("utf-8", errors="replace")))
    return match.group(1) if match else None


def emit_db_event(phase, plugin, started, status, revision=None, level=None):
    log_event(
        "db.upgrade." + phase,
        level=level or logging.INFO,
        plugin=plugin,
        status=status,
        revision=revision,
        duration_ms=round((time.monotonic() - started) * 1000, 3),
    )


def init_db():

    # `db init` is idempotent and required for a fresh database.
    # `db upgrade` applies any pending migrations.
    say("[prerun] Initializing or upgrading db - start")
    log_event("db.upgrade.start", plugin="ckan", command="init+upgrade")
    started = time.monotonic()
    try:
        subprocess.check_output(["ckan", "-c", ckan_ini, "db", "init"], stderr=subprocess.STDOUT)
        subprocess.check_output(["ckan", "-c", ckan_ini, "db", "upgrade"], stderr=subprocess.STDOUT)
        say("[prerun] Initializing or upgrading db - end")
        emit_db_event("finish", "ckan", started, "ok", db_revision([]))
    except subprocess.CalledProcessError as e:
        emit_db_event("finish", "ckan", started, "error", level=logging.ERROR)
        if "OperationalError" in str(e.output):
            say("[prerun] Database not ready, waiting a bit before exit...")
            time.sleep(5)
            sys.exit(1)
        else:
            say(str(e))
            say(e.output)
            raise e


def run_term_translation_migrations(retry=None):
    """
    Run the gdi-userportal term translation migrations.

    This must run *after* CKAN DB init/upgrade so the core `term_translation`
    table exists. The migration runner itself is idempotent and will skip
    already-applied versions.
    """
    plugins = os.environ.get("CKAN__PLUGINS", "")
    if "gdi_userportal" not in plugins:
        say("[prerun] gdi_userportal plugin not enabled; skipping term translation migrations")
        return

    if retry is None:
        retry = 10
    elif retry == 0:
        say("[prerun] Term translation migrations failed after retries")
        sys.exit(1)

    cmd = ["ckan", "-c", ckan_ini, "gdi-userportal", "translations", "migrate"]
    say("[prerun] Running term translation migrations")
    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT)
        say("[prerun] Term translation migrations complete")
    except subprocess.CalledProcessError as e:
        output = ""
        try:
            output = (e.output or b"").decode("utf-8", errors="replace")
        except Exception:
            output = str(e.output)

        # If the schema isn't initialized yet, try to init/upgrade DB then retry.
        if ("term_translation" in output) and (("does not exist" in output) or ("UndefinedTable" in output)):
            say("[prerun] term_translation table missing; initializing/upgrading CKAN DB and retrying migrations")
            # Failures are not fatal here: the migration is retried below, and its error is
            # printed if it still fails. db init is idempotent.
            for db_args in (["init"], ["upgrade"], ["upgrade", "-p", "harvest"]):
                try:
                    subprocess.check_output(["ckan", "-c", ckan_ini, "db"] + db_args, stderr=subprocess.STDOUT)
                except subprocess.CalledProcessError as db_error:
                    say("[prerun] 'ckan db {}' failed, continuing:".format(" ".join(db_args)))
                    say(db_error.output.decode("utf-8", errors="replace") if db_error.output else str(db_error))
        else:
            say("[prerun] Term translation migrations failed, will retry")
            say(output)

        time.sleep(3)
        run_term_translation_migrations(retry=retry - 1)


def init_db_harvest():
    db_command = ["ckan", "-c", ckan_ini, "db", "upgrade", "-p", "harvest"]
    say("[prerun] Initializing or upgrading harvest db - start")
    log_event("db.upgrade.start", plugin="harvest", command="upgrade")
    started = time.monotonic()
    try:
        subprocess.check_output(db_command, stderr=subprocess.STDOUT)
        say("[prerun] Initializing or upgrading harvest db - end")
        emit_db_event("finish", "harvest", started, "ok", db_revision(["-p", "harvest"]))
    except subprocess.CalledProcessError as e:
        emit_db_event("finish", "harvest", started, "error", level=logging.ERROR)
        if "OperationalError" in str(e.output):
            say(e.output)
            say("[prerun] Database not ready, waiting a bit before exit...")
            time.sleep(5)
            sys.exit(1)
        else:
            say(str(e))
            say(e.output)
            raise e


def create_sysadmin():

    name = os.environ.get("CKAN_SYSADMIN_NAME")
    password = os.environ.get("CKAN_SYSADMIN_PASSWORD")
    email = os.environ.get("CKAN_SYSADMIN_EMAIL")

    if name and password and email:

        # Check if user exists
        command = ["ckan", "-c", ckan_ini, "user", "show", name]

        out = subprocess.check_output(command)
        if b"User:None" not in re.sub(rb"\s", b"", out):
            say("[prerun] Sysadmin user exists, skipping creation")
            return

        # Create user
        command = [
            "ckan",
            "-c",
            ckan_ini,
            "user",
            "add",
            name,
            "password=" + password,
            "email=" + email,
        ]

        returncode = subprocess.call(command)
        if returncode == 0:
            say("[prerun] Created user {0}".format(name))
        else:
            say("[prerun] Creating user {0} failed (exit code {1})".format(name, returncode))

        # Make it sysadmin
        command = ["ckan", "-c", ckan_ini, "sysadmin", "add", name]

        returncode = subprocess.call(command)
        if returncode == 0:
            say("[prerun] Made user {0} a sysadmin".format(name))
        else:
            say("[prerun] Making user {0} a sysadmin failed (exit code {1})".format(name, returncode))

        # cleanup permissions
        # We're running as root before pivoting to uwsgi and dropping privs
        data_dir = "%s/storage" % os.environ['CKAN_STORAGE_PATH']

        command = ["chown", "-R", "ckan:ckan-sys", data_dir]
        subprocess.call(command)
        say("[prerun] Ensured storage directory is owned by ckan")

if __name__ == "__main__":

    log_event("startup", **startup_settings(os.environ))
    maintenance = os.environ.get("MAINTENANCE_MODE", "").lower() == "true"

    if maintenance:
        say("[prerun] Maintenance mode, skipping setup...")
    else:
        update_plugins()
        update_database()
        check_main_db_connection()
        # Replicas start together: one at a time changes the database.
        with prerun_lock():
            init_db()
            init_db_harvest()
            run_term_translation_migrations()
            check_solr_connection()
            create_sysadmin()