"""Loopback-only FastAPI endpoints and private SQLite-backed browser sessions."""

import asyncio
import json
import os
import re
import secrets
import time
from typing import Annotated, Literal

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.shared.exceptions import MCPError
from pydantic import Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import agent, evidence, map_view, rag, session_store
from app.core import Area, Contract, Coord, FeatureRef, ROOT, SelectionRevision, VAR, coordinate, local_connection
from app.local_model import DEFAULT_MODEL_MODE, MODEL_4B, MODEL_8B

WEB = ROOT / "app/web_static"
SESSION_DB = VAR / "core-sessions.sqlite3"
app = FastAPI(title="JIWARAK GIS", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
app.mount("/static", StaticFiles(directory=WEB), name="static")
app.mount("/leaflet", StaticFiles(directory=VAR / "web/leaflet", check_dir=False), name="leaflet")
turn_lock = asyncio.Lock()
model_choice = os.environ.get("GEOMIND_MODEL", DEFAULT_MODEL_MODE)
MODEL_MODES = {"8b-thinking": (MODEL_8B, True), "4b-thinking": (MODEL_4B, True), "4b": (MODEL_4B, False)}
if model_choice not in MODEL_MODES:
    raise RuntimeError("Use an approved explicit GEOMIND_MODEL setting")


class TurnInput(Contract):
    merge_confirmed: bool = False
    question: str = Field(min_length=1, max_length=500)
    selection: Area | None = None
    candidate_id: str | None = Field(default=None, max_length=40)
    selection_revision: SelectionRevision | None = None
    shortcut: agent.Shortcut | None = None

    @model_validator(mode="after")
    def check_question(self):
        if not self.question.strip():
            raise ValueError("A question is required")
        return self


LayerName = Literal["boundary", "roads", "labels", "landuse", "services", "buildings", "abc"]


class ViewInput(Contract):
    center: Coord
    zoom: Annotated[int, Field(ge=8, le=18, strict=True)]
    layers: Annotated[list[LayerName], Field(max_length=7)]
    selection: Area | None = None
    selection_revision: SelectionRevision = 0
    shown_turn: Annotated[int, Field(gt=0, strict=True)] | None = None
    active_feature: FeatureRef | None = None

    @model_validator(mode="after")
    def check_view(self):
        coordinate(self.center)
        if len(set(self.layers)) != len(self.layers) or (self.active_feature and not self.shown_turn):
            raise ValueError("Invalid map layers or active result")
        return self


class RenameInput(Contract):
    title: Annotated[str, Field(min_length=1, max_length=80)]


def state_db():
    return session_store.connect(SESSION_DB)


def require_session(db, session_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", session_id):
        raise HTTPException(404, "المحادثة غير موجودة.")
    row = session_store.session_record(db, session_id)
    if row is None:
        raise HTTPException(404, "المحادثة غير موجودة.")
    return row


@app.middleware("http")
async def local_policy(request: Request, call_next):
    expected = {f"http://{request.headers.get('host', '')}"}
    origin = request.headers.get("origin")
    if (origin and origin not in expected) or request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "المصدر غير مسموح."}, status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


@app.get("/api/health")
def health():
    try:
        with local_connection("runtime") as db:
            readonly = db.execute("SHOW transaction_read_only").fetchone()[0] == "on"
            pg = db.execute("SELECT PostGIS_Lib_Version()").fetchone()[0]
    except (OSError, psycopg.Error, KeyError, AttributeError):
        readonly, pg = False, None
    model, think = MODEL_MODES[model_choice]
    return {"postgis": pg, "readonly": readonly, "rag_index": bool(rag.verified_rows()),
            "model": model, "thinking": think}


@app.post("/api/sessions", status_code=201)
def new_session():
    session_id = secrets.token_urlsafe(24)
    with state_db() as db:
        stamp = session_store.now()
        db.execute("INSERT INTO session(id,state,history,created_at,updated_at) VALUES (?,?,?,?,?)",
                   (session_id, "{}", "[]", stamp, stamp))
    return {"id": session_id}


@app.get("/api/sessions")
def conversations():
    with state_db() as db:
        rows = db.execute("SELECT id,title,created_at,updated_at FROM session ORDER BY updated_at DESC,id")
        return {"sessions": [dict(row) for row in rows]}


@app.get("/api/sessions/{session_id}")
def history(session_id):
    with state_db() as db:
        row = require_session(db, session_id)
        state, view = json.loads(row["state"]), json.loads(row["view"])
        return {"id": session_id, "title": row["title"], "history": session_store.read_history(db, session_id),
                "reference_name": state.get("name") if state.get("map_selection") == view.get("selection")
                and state.get("selection_revision") == view.get("selection_revision") else None,
                "page_cursor": (state.get("nearby_page") or {}).get("cursor"),
                "view": view, "selection_revision": max(state.get("selection_revision", 0),
                                                         view.get("selection_revision", 0))}


@app.patch("/api/sessions/{session_id}")
def rename_session(session_id: str, body: RenameInput):
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(422, "أدخل اسمًا للمحادثة.")
    with state_db() as db:
        require_session(db, session_id)
        db.execute("UPDATE session SET title=?,updated_at=? WHERE id=?", (title, session_store.now(), session_id))
    return {"id": session_id, "title": title}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    if turn_lock.locked():
        raise HTTPException(409, "انتظر انتهاء التحليل قبل حذف المحادثة.")
    async with turn_lock:
        with state_db() as db:
            require_session(db, session_id)
            db.execute("DELETE FROM session WHERE id=?", (session_id,))
    return {"deleted": True}


@app.put("/api/sessions/{session_id}/view")
def save_view(session_id: str, body: ViewInput):
    with state_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = require_session(db, session_id)
        previous = json.loads(row["view"])
        if body.selection_revision < previous.get("selection_revision", 0):
            raise HTTPException(409, "تغيّر تحديد الخريطة.")
        if body.shown_turn:
            selected = db.execute("SELECT response FROM turn WHERE id=? AND session_id=?",
                                  (body.shown_turn, session_id)).fetchone()
            if selected is None or body.active_feature and not any(
                f.get("properties", {}).get("id") == body.active_feature
                for f in json.loads(selected["response"]).get("features", [])
            ):
                raise HTTPException(409, "النتيجة غير متاحة في هذه المحادثة.")
        db.execute("UPDATE session SET view=? WHERE id=?", (body.model_dump_json(), session_id))
    return {"saved": True}


@app.post("/api/sessions/{session_id}/turns")
async def chat(session_id: str, body: TurnInput, request: Request):
    if body.shortcut and body.candidate_id:
        raise HTTPException(422, "اختر أمرًا واحدًا في كل طلب.")
    if turn_lock.locked():
        raise HTTPException(409, "هناك تحليل جارٍ. أعد المحاولة بعد اكتماله.")
    async with turn_lock:
        with state_db() as db:
            stored = require_session(db, session_id)
        current = json.loads(stored["state"])
        token = evidence.case.set(evidence.allowed(request.headers.get("x-geomind-evidence")))
        started = time.monotonic()
        try:
            evidence.record("turn_input", question=body.question, initial_state=current,
                            selection=body.selection.model_dump(mode="json") if body.selection else None,
                            model=MODEL_MODES[model_choice][0], thinking=MODEL_MODES[model_choice][1])
            try:
                outcome, next_state = await agent.turn(body.question, current, body.selection,
                                                       *MODEL_MODES[model_choice], body.candidate_id,
                                                       shortcut=body.shortcut, selection_revision=body.selection_revision,
                                                       merge_confirmed=body.merge_confirmed)
            except (OSError, MCPError, TimeoutError):
                outcome = agent.public_result("error", "تعذّر الاتصال بأدوات التحليل المحلية.")
                next_state = current
            evidence.record("turn_result", response=outcome, elapsed_s=time.monotonic() - started)
        finally:
            evidence.case.reset(token)
        area = (outcome.get("scope") or {}).get("area") or {}
        if body.candidate_id and outcome["status"] == "ok" and area.get("kind") == "point":
            revision = max(current.get("selection_revision", 0), body.selection_revision or 0) + 1
            if revision > 2**31 - 1:
                raise HTTPException(409, "بلغ التحديد حد التحديثات. ابدأ محادثة جديدة.")
            point = Area.model_validate(area)
            name = next_state.get("name")
            next_state = agent.bind_map_selection(next_state, point, revision)
            agent.remember_place(next_state, point.center, name)
            outcome["resolved_selection"] = {"selection": next_state["map_selection"], "selection_revision": revision}
        if outcome.get("resolved_selection"):
            outcome["reference_name"] = next_state.get("name")
        outcome["model"] = MODEL_MODES[model_choice][0]
        outcome["thinking"] = MODEL_MODES[model_choice][1]
        with state_db() as db:
            outcome["turn_id"], outcome["stale"] = session_store.append_turn(db, session_id, body, outcome, next_state)
        saved = current if outcome["stale"] else next_state
        outcome["page_cursor"] = (saved.get("nearby_page") or {}).get("cursor")
        return outcome


@app.get("/api/map/features")
def map_features(bbox: str, zoom: int, layers: str | None = None):
    if len(bbox) > 160 or not 0 <= zoom <= 20 or (layers is not None and len(layers) > 70):
        raise HTTPException(422, "حدود العرض غير صالحة.")
    try:
        bounds = tuple(float(part) for part in bbox.split(","))
        if len(bounds) != 4:
            raise ValueError
        visible = set(map_view.LAYERS) if layers is None else set(layers.split(",")) if layers else set()
        if visible - map_view.LAYERS.keys():
            raise ValueError("Unknown display layer")
        return map_view.viewport(bounds, zoom, visible)
    except (ValueError, OverflowError):
        raise HTTPException(422, "حدود العرض غير صالحة.") from None
    except (OSError, psycopg.Error, KeyError):
        return {"type": "FeatureCollection", "features": [], "available": False}
