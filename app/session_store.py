"""Local conversation storage with atomic migration and ordered, durable turns."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


VERSION = 3


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def backup_legacy(path: Path) -> None:
    """Capture the legacy database while the migration holds its write reservation."""
    target = path.with_name(f"{path.stem}.pre-g3-{uuid4().hex[:8]}.sqlite3")
    partial = target.with_suffix(".sqlite3.partial")
    partial.touch(exist_ok=False)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(partial)) as backup:
            source.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("Legacy conversation backup failed integrity check")
    partial.rename(target)


def migrate(db: sqlite3.Connection, path: Path) -> None:
    """Preserve surviving legacy turns and rebuild their latest visible map result."""
    if db.execute("PRAGMA user_version").fetchone()[0] == VERSION:
        return
    db.execute("BEGIN IMMEDIATE")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == VERSION:
        return
    if version != 0:
        raise sqlite3.DatabaseError("Unsupported conversation schema")
    legacy = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session'").fetchone()
    if legacy and db.execute("SELECT 1 FROM session LIMIT 1").fetchone():
        backup_legacy(path)
    db.execute("""CREATE TABLE IF NOT EXISTS session(
        id TEXT PRIMARY KEY, state TEXT NOT NULL, history TEXT NOT NULL)""")
    db.execute("ALTER TABLE session ADD COLUMN title TEXT NOT NULL DEFAULT 'محادثة جديدة'")
    db.execute("ALTER TABLE session ADD COLUMN created_at TEXT")
    db.execute("ALTER TABLE session ADD COLUMN updated_at TEXT")
    db.execute("ALTER TABLE session ADD COLUMN view TEXT NOT NULL DEFAULT '{}'")
    db.execute("""CREATE TABLE turn (
        id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        question TEXT NOT NULL, parameters TEXT NOT NULL, response TEXT NOT NULL,
        context TEXT NOT NULL, created_at TEXT)""")
    db.execute("CREATE INDEX conversation_turns ON turn(session_id, id)")
    for row in db.execute("SELECT id,state,history FROM session"):
        session_id = row["id"]
        state = json.loads(row["state"])
        history = json.loads(row["history"])
        view = {"selection": (state["map_selection"] if "map_selection" in state else state.get("area")),
                "selection_revision": state.get("selection_revision", 0)}
        title = "محادثة جديدة"
        for old in history:
            response = old["response"]
            turn_id = db.execute(
                "INSERT INTO turn(session_id,question,parameters,response,context) VALUES(?,?,?,?,?)",
                (session_id, old["question"], "{}", encode(response), "{}")).lastrowid
            if response.get("features") or response.get("geometries") or response.get("page"):
                view["shown_turn"] = turn_id
        if history:
            title = title_from_question(history[0]["question"])
        db.execute("UPDATE session SET title=?,view=? WHERE id=?", (title, encode(view), session_id))
    db.execute(f"PRAGMA user_version={VERSION}")


@contextmanager
def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        migrate(db, path)
        if db.in_transaction:
            db.commit()
        yield db


def title_from_question(question: str) -> str:
    return " ".join(question.split())[:70] or "محادثة جديدة"


def session_record(db: sqlite3.Connection, session_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT id,title,created_at,updated_at,state,view FROM session WHERE id=?",
                      (session_id,)).fetchone()


def read_history(db: sqlite3.Connection, session_id: str) -> list[dict]:
    history = []
    for row in db.execute("""SELECT id,question,parameters,response,created_at FROM turn
                             WHERE session_id=? ORDER BY id""", (session_id,)):
        params, response = json.loads(row["parameters"]), json.loads(row["response"])
        revision = response.get("resolved_selection", {}).get("selection_revision", params.get("selection_revision"))
        if revision is None and params:
            revision = (response.get("page") or {}).get("selection_revision", 0)
        history.append({"id": row["id"], "question": row["question"], "response": response,
                        "created_at": row["created_at"], "selection_revision": revision,
                        "is_next_page": (params.get("shortcut") or {}).get("action") in {"next_page", "next_batch_page"}})
    return history


def append_turn(db: sqlite3.Connection, session_id: str, body, outcome: dict, context: dict) -> tuple[int, bool]:
    """Persist result and conversational state together, retaining older turns on map changes."""
    db.execute("BEGIN IMMEDIATE")
    row = session_record(db, session_id)
    view = json.loads(row["view"])
    stamp = now()
    first = not db.execute("SELECT 1 FROM turn WHERE session_id=? LIMIT 1", (session_id,)).fetchone()
    attributes = body.model_dump(mode="json")
    turn_id = db.execute("""INSERT INTO turn(session_id,question,parameters,response,context,created_at)
                            VALUES(?,?,?,?,?,?)""",
                         (session_id, body.question, encode(attributes), encode(outcome), encode(context), stamp)).lastrowid
    revision = body.selection_revision
    base_revision = revision if revision is not None else context.get("selection_revision", 0)
    if revision is None and outcome.get("resolved_selection"):
        # The first candidate response advances the revision before any map click.
        base_revision -= 1
    stale = view.get("selection_revision", 0) > base_revision
    if not stale:
        if outcome.get("resolved_selection"):
            view.update(outcome["resolved_selection"])
        elif revision is not None:
            view.update(selection=attributes["selection"], selection_revision=revision)
        if outcome.get("features") or outcome.get("geometries") or outcome.get("page") or (
                outcome.get("status") == "empty" and outcome.get("trace")):
            view.update(shown_turn=turn_id, active_feature=None)
    title = title_from_question(body.question) if first and row["title"] == "محادثة جديدة" else row["title"]
    db.execute("UPDATE session SET title=?,updated_at=?,state=?,view=? WHERE id=?",
               (title, stamp, row["state"] if stale else encode(context), encode(view), session_id))
    return turn_id, stale
