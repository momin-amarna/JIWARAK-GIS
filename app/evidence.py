"""Optional local acceptance receipts, enabled only for explicitly tagged evaluation turns."""

import contextvars
import hashlib
import json
import os
import re
import time

from app.core import VAR

case = contextvars.ContextVar("acceptance_case", default=None)
CASE_ID = re.compile(r"(?:DEV|FINAL|UI)-[A-Z0-9-]{1,36}")


def allowed(value):
    return value if value and os.environ.get("GEOMIND_EVIDENCE") == "1" and CASE_ID.fullmatch(value) else None


def sanitize(value):
    if isinstance(value, bytes):
        return {"wkb_bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]
    return value


def record(event, **fields):
    identity = case.get() or allowed(os.environ.get("GEOMIND_EVIDENCE_CASE"))
    if identity is None:
        return
    path = VAR / "evidence/core" / f"{identity}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"event": event, "time": time.time(), **fields}, ensure_ascii=False) + "\n")


class EvidenceCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=None):
        record("sql", template=str(query), parameters=sanitize(params))
        return self.cursor.execute(query, params)
