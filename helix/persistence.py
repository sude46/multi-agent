"""每场运行一个 SQLite 快照：状态可恢复，事件、工件和裁决可查询。

run.json 仍然写，作为人看的审计快照；run.db 才是续跑的事实源。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DB_NAME = "run.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    scenario TEXT NOT NULL,
    mode TEXT NOT NULL,
    brief TEXT NOT NULL,
    workdir TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'local',
    status TEXT NOT NULL,
    stage TEXT NOT NULL,
    reason TEXT NOT NULL,
    beat INTEGER NOT NULL,
    state TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    beat INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    agent TEXT NOT NULL,
    action TEXT NOT NULL,
    lane TEXT NOT NULL,
    PRIMARY KEY (run_id, beat, seq)
);
CREATE TABLE IF NOT EXISTS artifacts (
    run_id TEXT NOT NULL,
    art_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    rev INTEGER NOT NULL,
    body TEXT NOT NULL,
    history TEXT NOT NULL,
    PRIMARY KEY (run_id, art_id)
);
CREATE TABLE IF NOT EXISTS decisions (
    run_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (run_id, decision_id)
);
PRAGMA user_version = 2;
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path(workdir: Path) -> Path:
    return Path(workdir) / DB_NAME


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    if "owner" not in columns:
        conn.execute("ALTER TABLE runs ADD COLUMN owner TEXT NOT NULL DEFAULT 'local'")
        conn.commit()
    return conn


def save_run(engine, state: dict) -> Path:
    """把整场状态、事件、工件和裁决写进这场自己的 run.db。"""
    path = db_path(engine.workdir)
    snapshot = engine.snapshot()
    now = _now()
    scenario = snapshot.get("scenario") or {}
    with closing(connect(path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO runs (
                    id, scenario, mode, brief, workdir, owner, status, stage, reason,
                    beat, state, snapshot, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    scenario = excluded.scenario,
                    mode = excluded.mode,
                    brief = excluded.brief,
                    workdir = excluded.workdir,
                    owner = excluded.owner,
                    status = excluded.status,
                    stage = excluded.stage,
                    reason = excluded.reason,
                    beat = excluded.beat,
                    state = excluded.state,
                    snapshot = excluded.snapshot,
                    updated_at = excluded.updated_at
                """,
                (
                    engine.id,
                    str(scenario.get("id") or ""),
                    str(scenario.get("mode") or ""),
                    str(scenario.get("brief") or ""),
                    str(engine.workdir),
                    str(getattr(engine, "owner", "local")),
                    str(engine.status),
                    str(engine.stage),
                    str(engine.reason),
                    int(engine.beat_no),
                    json.dumps(state, ensure_ascii=False),
                    json.dumps(snapshot, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            conn.execute("DELETE FROM events WHERE run_id = ?", (engine.id,))
            for beat in engine.beats:
                for seq, lane in enumerate(beat.get("lanes") or []):
                    conn.execute(
                        "INSERT INTO events (run_id, beat, seq, agent, action, lane) VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            engine.id,
                            int(beat.get("beat") or 0),
                            seq,
                            str(lane.get("agent") or ""),
                            str(lane.get("action") or ""),
                            json.dumps(lane, ensure_ascii=False),
                        ),
                    )
            conn.execute("DELETE FROM artifacts WHERE run_id = ?", (engine.id,))
            for record in engine.store.items.values():
                conn.execute(
                    "INSERT INTO artifacts (run_id, art_id, kind, title, rev, body, history) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        engine.id,
                        record["id"],
                        record["kind"],
                        record["title"],
                        int(record["rev"]),
                        json.dumps(record["body"], ensure_ascii=False),
                        json.dumps(record.get("history") or [], ensure_ascii=False),
                    ),
                )
            conn.execute("DELETE FROM decisions WHERE run_id = ?", (engine.id,))
            for decision in engine.decisions:
                conn.execute(
                    "INSERT INTO decisions (run_id, decision_id, body) VALUES (?, ?, ?)",
                    (engine.id, decision["id"], json.dumps(decision, ensure_ascii=False)),
                )
    return path


def load_snapshot(path: Path, run_id: str | None = None) -> dict | None:
    with closing(connect(path)) as conn:
        if run_id:
            row = conn.execute("SELECT snapshot FROM runs WHERE id = ?", (run_id,)).fetchone()
        else:
            row = conn.execute("SELECT snapshot FROM runs ORDER BY updated_at DESC LIMIT 1").fetchone()
        return json.loads(row["snapshot"]) if row else None


def summary(path: Path) -> dict | None:
    with closing(connect(path)) as conn:
        row = conn.execute(
            "SELECT id, scenario, mode, brief, workdir, owner, status, stage, reason, beat, created_at, updated_at "
            "FROM runs ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "scenario": row["scenario"],
            "mode": row["mode"],
            "brief": row["brief"],
            "workdir": row["workdir"],
            "owner": row["owner"],
            "status": row["status"],
            "stage": row["stage"],
            "reason": row["reason"],
            "beats": row["beat"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }


def find_run(run_id: str, workspace: Path) -> Path | None:
    """按运行编号找 run.db：先看同名目录，再扫一遍工作区。"""
    workspace = Path(workspace)
    direct = db_path(workspace / run_id)
    if direct.exists():
        try:
            if load_snapshot(direct, run_id) is not None:
                return direct
        except sqlite3.Error:
            pass
    for path in sorted(workspace.glob(f"*/{DB_NAME}")):
        try:
            with closing(connect(path)) as conn:
                row = conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
        except sqlite3.Error:
            continue
        if row:
            return path
    return None


def list_summaries(workspace: Path, owner: str | None = None) -> list[dict]:
    rows = []
    for path in sorted(Path(workspace).glob(f"*/{DB_NAME}")):
        try:
            item = summary(path)
        except sqlite3.Error:
            continue
        if item and (owner is None or item.get("owner") == owner):
            rows.append(item)
    rows.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return rows
