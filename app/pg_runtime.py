"""Manage only the dedicated workspace PostgreSQL instance."""

import argparse
import json
import secrets
import socket
import subprocess
from pathlib import Path

from app.core import VAR, DB_PORT

BIN = Path("C:/Program Files/PostgreSQL/14/bin")
CLUSTER = VAR / "core-pg"
SECRET = VAR / "core-pg-admin.json"
ROLE_RULES = b"""# Limit application roles to the dedicated database.
local palestine_geomind geomind_import,geomind_runtime scram-sha-256
local all geomind_import,geomind_runtime reject
host palestine_geomind geomind_import,geomind_runtime 127.0.0.1/32 scram-sha-256
host all geomind_import,geomind_runtime all reject

"""


def invoke(name, *options, check=True):
    return subprocess.run([BIN / f"{name}.exe", *map(str, options)],
                          check=check, creationflags=subprocess.CREATE_NO_WINDOW)


def restrict_database_roles():
    rules = CLUSTER / "pg_hba.conf"
    original = rules.read_bytes()
    if not original.startswith(ROLE_RULES):
        staged = CLUSTER / "pg_hba.conf.geomind"
        with staged.open("xb") as handle:
            handle.write(ROLE_RULES + original)
        staged.replace(rules)


def check_tools():
    for name in ("initdb.exe", "pg_ctl.exe", "postgres.exe"):
        if not (BIN / name).is_file():
            raise RuntimeError(f"Missing PostgreSQL tool: {BIN / name}. Check the PostgreSQL 14 installation.")


def initialize():
    check_tools()
    if CLUSTER.exists() or SECRET.exists():
        raise RuntimeError("Workspace cluster already exists; inspect it before initializing")
    VAR.mkdir(exist_ok=True)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", DB_PORT))
    password = secrets.token_urlsafe(32)
    pin = VAR / "core-pg-init.secret"
    with pin.open("x", encoding="ascii") as f:
        f.write(password + "\n")
    try:
        invoke("initdb", "-D", CLUSTER, "-U", "postgres", "--auth=scram-sha-256",
               "--encoding=UTF8", "--locale=C", f"--pwfile={pin}")
    finally:
        pin.unlink(missing_ok=True)
    restrict_database_roles()
    with SECRET.open("x", encoding="utf-8") as f:
        json.dump({"password": password, "port": DB_PORT}, f)


def manage(action):
    if action == "init":
        initialize()
        return
    if not (CLUSTER / "PG_VERSION").is_file() or not SECRET.is_file():
        raise RuntimeError("Expected a registered workspace PostgreSQL instance")
    if action == "start":
        check_tools()
        rc = invoke("pg_ctl", "-D", CLUSTER, "status", check=False).returncode
        if rc == 0:
            return
        if rc != 3:
            raise RuntimeError("Could not confirm workspace cluster stopped")
        invoke("pg_ctl", "-D", CLUSTER, "-l", VAR / "core-postgres.log", "-w", "-t", "45",
               "-o", f"-h 127.0.0.1 -p {DB_PORT} -c shared_buffers=64MB -c max_connections=20", "start")
    elif action == "restrict-roles":
        restrict_database_roles()
        if invoke("pg_ctl", "-D", CLUSTER, "status", check=False).returncode == 0:
            invoke("pg_ctl", "-D", CLUSTER, "reload")
    else:
        invoke("pg_ctl", "-D", CLUSTER, "-w", "-t", "45", "-m", "fast", "stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "start", "stop", "restrict-roles"))
    manage(parser.parse_args().action)
