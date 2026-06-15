"""
Feature Flag & Remote Config Engine - Backend Server
FastAPI + SQLite + WebSocket real-time push
"""

import asyncio
import json
import hashlib
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Any, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ─── Database Setup ─────────────────────────────────────────────────────────

DB_PATH = "flags.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS feature_flags (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT UNIQUE NOT NULL,
            enabled     INTEGER NOT NULL DEFAULT 0,
            description TEXT DEFAULT '',
            targeting   TEXT DEFAULT 'everyone',
            rollout_pct INTEGER DEFAULT 100,
            updated_at  REAL
        );

        CREATE TABLE IF NOT EXISTS configs (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            key        TEXT UNIQUE NOT NULL,
            value      TEXT NOT NULL,
            value_type TEXT DEFAULT 'string',
            updated_at REAL
        );
    """)
    # Seed some example data if empty
    c.execute("SELECT COUNT(*) FROM feature_flags")
    if c.fetchone()[0] == 0:
        now = time.time()
        c.executemany(
            "INSERT INTO feature_flags (name, enabled, description, targeting, rollout_pct, updated_at) VALUES (?,?,?,?,?,?)",
            [
                ("new_checkout_flow", 1, "Redesigned checkout UX", "beta", 100, now),
                ("dark_mode_beta",    0, "Dark theme experiment",  "everyone", 100, now),
                ("ai_recommendations",1, "ML-powered suggestions", "everyone", 100, now),
            ]
        )
        c.executemany(
            "INSERT INTO configs (key, value, value_type, updated_at) VALUES (?,?,?,?)",
            [
                ("welcome_message",   "Hello, World!", "string", now),
                ("max_login_attempts","5",             "int",    now),
                ("api_timeout_ms",    "3000",          "int",    now),
            ]
        )
    conn.commit()
    conn.close()


# ─── WebSocket Connection Manager ───────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, event: str, data: dict):
        payload = json.dumps({"event": event, "data": data})
        dead = []
        for ws in self.active:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    def client_count(self) -> int:
        return len(self.active)


manager = ConnectionManager()


# ─── Pydantic Models ─────────────────────────────────────────────────────────

class FlagCreate(BaseModel):
    name: str
    enabled: bool = False
    description: str = ""
    targeting: str = "everyone"
    rollout_pct: int = 100

class FlagUpdate(BaseModel):
    enabled: Optional[bool] = None
    description: Optional[str] = None
    targeting: Optional[str] = None
    rollout_pct: Optional[int] = None

class ConfigCreate(BaseModel):
    key: str
    value: str
    value_type: str = "string"

class ConfigUpdate(BaseModel):
    value: str
    value_type: Optional[str] = None

class EvalRequest(BaseModel):
    flag_name: str
    user_id: str
    attributes: dict[str, Any] = {}


# ─── Helper: Flag Evaluation ─────────────────────────────────────────────────

def evaluate_flag(flag: dict, user_id: str, attributes: dict) -> bool:
    if not flag["enabled"]:
        return False
    targeting = flag["targeting"]
    rollout   = flag["rollout_pct"]

    if targeting == "everyone":
        pass
    elif targeting == "beta":
        if not attributes.get("beta_user", False):
            return False
    elif targeting == "internal":
        if not attributes.get("internal", False):
            return False

    # Deterministic percentage rollout via hash
    if rollout < 100:
        bucket = int(hashlib.md5(f"{flag['name']}:{user_id}".encode()).hexdigest(), 16) % 100
        if bucket >= rollout:
            return False

    return True


# ─── App Lifespan ─────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="Feature Flag Engine", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ─── Feature Flag Endpoints ──────────────────────────────────────────────────

@app.get("/flags")
def list_flags():
    conn = get_db()
    rows = conn.execute("SELECT * FROM feature_flags ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/flags", status_code=201)
async def create_flag(body: FlagCreate):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO feature_flags (name, enabled, description, targeting, rollout_pct, updated_at) VALUES (?,?,?,?,?,?)",
            (body.name, int(body.enabled), body.description, body.targeting, body.rollout_pct, time.time())
        )
        conn.commit()
        flag = dict(conn.execute("SELECT * FROM feature_flags WHERE name=?", (body.name,)).fetchone())
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"Flag '{body.name}' already exists")
    finally:
        conn.close()
    await manager.broadcast("flag_created", flag)
    return flag


@app.patch("/flags/{name}")
async def update_flag(name: str, body: FlagUpdate):
    conn = get_db()
    row = conn.execute("SELECT * FROM feature_flags WHERE name=?", (name,)).fetchone()
    if not row:
        raise HTTPException(404, f"Flag '{name}' not found")

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updates["updated_at"] = time.time()
    if "enabled" in updates:
        updates["enabled"] = int(updates["enabled"])

    set_clause = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE feature_flags SET {set_clause} WHERE name=?", (*updates.values(), name))
    conn.commit()
    flag = dict(conn.execute("SELECT * FROM feature_flags WHERE name=?", (name,)).fetchone())
    conn.close()
    await manager.broadcast("flag_updated", flag)
    return flag


@app.delete("/flags/{name}")
async def delete_flag(name: str):
    conn = get_db()
    row = conn.execute("SELECT * FROM feature_flags WHERE name=?", (name,)).fetchone()
    if not row:
        raise HTTPException(404, f"Flag '{name}' not found")
    conn.execute("DELETE FROM feature_flags WHERE name=?", (name,))
    conn.commit()
    conn.close()
    await manager.broadcast("flag_deleted", {"name": name})
    return {"deleted": name}


@app.post("/flags/evaluate")
def evaluate(body: EvalRequest):
    conn = get_db()
    row = conn.execute("SELECT * FROM feature_flags WHERE name=?", (body.flag_name,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, f"Flag '{body.flag_name}' not found")
    result = evaluate_flag(dict(row), body.user_id, body.attributes)
    return {"flag": body.flag_name, "enabled": result, "user_id": body.user_id}


# ─── Config Endpoints ─────────────────────────────────────────────────────────

@app.get("/configs")
def list_configs():
    conn = get_db()
    rows = conn.execute("SELECT * FROM configs ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/configs", status_code=201)
async def create_config(body: ConfigCreate):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO configs (key, value, value_type, updated_at) VALUES (?,?,?,?)",
            (body.key, body.value, body.value_type, time.time())
        )
        conn.commit()
        config = dict(conn.execute("SELECT * FROM configs WHERE key=?", (body.key,)).fetchone())
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"Config '{body.key}' already exists")
    finally:
        conn.close()
    await manager.broadcast("config_created", config)
    return config


@app.patch("/configs/{key}")
async def update_config(key: str, body: ConfigUpdate):
    conn = get_db()
    row = conn.execute("SELECT * FROM configs WHERE key=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, f"Config '{key}' not found")
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updates["updated_at"] = time.time()
    set_clause = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE configs SET {set_clause} WHERE key=?", (*updates.values(), key))
    conn.commit()
    config = dict(conn.execute("SELECT * FROM configs WHERE key=?", (key,)).fetchone())
    conn.close()
    await manager.broadcast("config_updated", config)
    return config


@app.delete("/configs/{key}")
async def delete_config(key: str):
    conn = get_db()
    row = conn.execute("SELECT * FROM configs WHERE key=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, f"Config '{key}' not found")
    conn.execute("DELETE FROM configs WHERE key=?", (key,))
    conn.commit()
    conn.close()
    await manager.broadcast("config_deleted", {"key": key})
    return {"deleted": key}


# ─── WebSocket Endpoint ───────────────────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    # Send full snapshot on connect
    conn = get_db()
    flags   = [dict(r) for r in conn.execute("SELECT * FROM feature_flags").fetchall()]
    configs = [dict(r) for r in conn.execute("SELECT * FROM configs").fetchall()]
    conn.close()
    await ws.send_text(json.dumps({"event": "snapshot", "data": {"flags": flags, "configs": configs}}))
    try:
        while True:
            await ws.receive_text()  # keep-alive pings
    except WebSocketDisconnect:
        manager.disconnect(ws)


# ─── Health & Stats ───────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "connected_clients": manager.client_count()}
