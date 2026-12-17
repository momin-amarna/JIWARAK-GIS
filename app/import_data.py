"""Provision an isolated PostGIS database and import the academic snapshot."""

import gzip
import hashlib
import json
import secrets
from pathlib import Path

import psycopg
from psycopg import sql

from app.core import ROOT, VAR, DB_PORT, local_connection

DATABASE = "palestine_geomind"
IMPORTER = "geomind_import"
RUNTIME = "geomind_runtime"


def administrator(dbname, *, autocommit=False):
    credential = json.loads((VAR / "core-pg-admin.json").read_bytes())
    if credential["port"] != DB_PORT:
        raise RuntimeError("Workspace cluster port mismatch")
    db = psycopg.connect(host="127.0.0.1", port=DB_PORT, user="postgres", dbname=dbname,
                         password=credential["password"], connect_timeout=5, autocommit=autocommit)
    actual = db.execute("SHOW data_directory").fetchone()[0]
    if Path(actual).resolve() != (VAR / "core-pg").resolve():
        db.close()
        raise RuntimeError("Refusing to modify an unrelated PostgreSQL cluster")
    if not autocommit:
        db.rollback()
    return db


def bootstrap():
    secret_path = VAR / "core-db.json"
    with administrator("postgres", autocommit=True) as admin:
        collision = admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DATABASE,)).fetchone()
        roles = admin.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", ([IMPORTER, RUNTIME],)).fetchall()
        if collision or roles or secret_path.exists():
            raise RuntimeError("Dedicated database/roles or local receipt already exist; inspect before resuming")
        credentials = {role: secrets.token_urlsafe(32) for role in ("import", "runtime")}
        VAR.mkdir(exist_ok=True)
        with secret_path.open("x", encoding="utf-8") as f:
            json.dump(credentials, f)
        try:
            with admin.transaction():
                for label, role in (("import", IMPORTER), ("runtime", RUNTIME)):
                    admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB "
                                          "NOCREATEROLE NOINHERIT NOREPLICATION").format(
                        sql.Identifier(role), sql.Literal(credentials[label])))
            admin.execute("CREATE DATABASE palestine_geomind OWNER geomind_import")
        except psycopg.Error as exc:
            raise RuntimeError(f"Bootstrap stopped ({exc.sqlstate}); inspect dedicated objects") from None
    with administrator(DATABASE) as admin:
        admin.execute("CREATE EXTENSION postgis")
        admin.execute("REVOKE CONNECT, TEMPORARY ON DATABASE palestine_geomind FROM PUBLIC")
        admin.execute("GRANT CONNECT ON DATABASE palestine_geomind TO geomind_runtime")
        admin.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        admin.execute("ALTER ROLE geomind_runtime IN DATABASE palestine_geomind "
                      "SET default_transaction_read_only=true")
        admin.execute("ALTER ROLE geomind_runtime IN DATABASE palestine_geomind "
                      "SET statement_timeout='15s'")
        version = admin.execute("SELECT PostGIS_Lib_Version()").fetchone()[0]
    print(f"Dedicated database configured with PostGIS {version}")


def preflight():
    with administrator("postgres") as db:
        if not db.execute("SELECT 1 FROM pg_available_extensions WHERE name='postgis' AND default_version IS NOT NULL").fetchone():
            raise RuntimeError("PostGIS is unavailable. Check the PostgreSQL 14 installation before importing.")


def load():
    data = ROOT / "data"
    checks = (data / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
    expected = {"catalog.dataset.csv.gz", "stats.population.csv.gz",
                *(f"geo.feature-{part:02}.csv.gz" for part in range(1, 5))}
    inputs = {}
    for line in checks:
        digest, name = line.split("  ")
        if name not in expected or name in inputs:
            raise ValueError("Unexpected or duplicate data file")
        path = data / name
        if path.resolve().parent != data or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Data integrity check failed")
        inputs[name] = path
    if set(inputs) != expected:
        raise ValueError("Incomplete data manifest")
    schema = (ROOT / "app/sql/001_core.sql").read_text(encoding="utf-8")
    if not schema.strip():
        raise ValueError("Missing schema")
    preflight()
    bootstrap()
    with local_connection("import") as db:
        db.execute("SET LOCAL statement_timeout='15min'")
        db.execute(schema)
        for table, count in (("geo.feature", 355204), ("stats.population", 891), ("catalog.dataset", 2)):
            target = sql.Identifier(*table.split("."))
            options = "FORMAT csv, ENCODING 'UTF8'"
            if table == "geo.feature":
                options += ", FORCE_NOT_NULL (original_name, search_name)"
            query = sql.SQL("COPY {} FROM STDIN WITH (" + options + ")").format(target)
            for name, path in inputs.items():
                if name == table + ".csv.gz" or (table == "geo.feature" and name.startswith("geo.feature-")):
                    with gzip.open(path, "rb") as stream, db.cursor().copy(query) as pipe:
                        while block := stream.read(1024 * 512):
                            pipe.write(block)
            if db.execute(sql.SQL("SELECT count(*) FROM {}").format(target)).fetchone()[0] != count:
                raise ValueError("Unexpected row count for " + table)
            db.execute(sql.SQL("ANALYZE {}").format(target))
            print(table, count, flush=True)


if __name__ == "__main__":
    load()
