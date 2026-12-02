"""本地调度台。"""

from __future__ import annotations

from contextlib import contextmanager
import os
import time

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from helix.arbiter import resolve as resolve_dispute
from helix.engine import STAGES, Engine
from helix.harness import load_harness
from helix.model_client import MISSING, OpenAIClient, model_status
from helix.live import answer_live
from helix import auth, logs, metrics, persistence, ratelimit
from helix.protocol import KIND_LABELS
from helix.scenario import ROOT, load_scenario
from helix.skillbook import REGISTRY
from helix.worker import queue as run_queue

WEB = ROOT / "web"
app = FastAPI(title="弦枢 Helix")
RUNS: dict[str, Engine] = {}


def _engine(run_id: str, user: dict) -> Engine:
    """内存里有就用内存；没有就从 run.db 恢复，并且只返回本账号的运行。"""
    engine = RUNS.get(run_id)
    if engine is None:
        try:
            engine = Engine.resume(run_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="没有这场运行") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        RUNS[run_id] = engine
    if engine.owner != user["username"]:
        raise HTTPException(status_code=404, detail="没有这场运行")
    return engine


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def _limit(limiter, key: str, message: str) -> None:
    allowed, retry = limiter.check(key)
    if not allowed:
        raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(retry)})


def _owned_runs(user: dict) -> list[dict]:
    return persistence.list_summaries(ROOT / "workspace", owner=user["username"])


def _check_quota(user: dict) -> None:
    rows = _owned_runs(user)
    if len(rows) >= _env_int("HELIX_MAX_RUNS_PER_USER", 50):
        raise HTTPException(status_code=429, detail="这个账号的运行数已达上限")
    active = sum(1 for row in rows if row.get("status") in ("queued", "running"))
    if active >= _env_int("HELIX_MAX_ACTIVE_PER_USER", 2):
        raise HTTPException(status_code=429, detail="这个账号同时在推进的运行太多")


def current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="需要登录")
    user = auth.user_from_token(authorization.split(" ", 1)[1].strip())
    if user is None:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    _limit(ratelimit.API_LIMITER, f"user:{user['username']}", "请求太频繁，稍后再试")
    return user


def _auth_limit(request: Request) -> None:
    host = request.client.host if request.client else "unknown"
    _limit(ratelimit.AUTH_LIMITER, f"auth:{host}", "登录尝试太频繁，稍后再试")


@contextmanager
def _exclusive(run_id: str):
    lock = run_queue.lock_for(run_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="这场正在后台推进")
    try:
        yield
    finally:
        lock.release()


@app.post("/api/auth/register")
def register(request: Request, body: dict = Body()) -> dict:
    _auth_limit(request)
    try:
        user = auth.register(str(body.get("username") or ""), str(body.get("password") or ""))
    except ValueError as exc:
        status = 409 if "已存在" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {"token": auth.issue_token(user), "user": user}


@app.post("/api/auth/login")
def login(request: Request, body: dict = Body()) -> dict:
    _auth_limit(request)
    user = auth.authenticate(str(body.get("username") or ""), str(body.get("password") or ""))
    if user is None:
        raise HTTPException(status_code=401, detail="用户名或密码不对")
    return {"token": auth.issue_token(user), "user": user}


def _meta() -> dict:
    harness = load_harness(REGISTRY)
    scenario = load_scenario()
    agents = [agent.public() for agent in harness.agents.values()]
    for agent in agents:
        if agent["id"] == "analyst":
            agent["private_resource"] = {
                "title": "委托方口径",
                "note": "只有需求分析师的 stakeholder.ask 能读到。它不在其他角色的上下文里。",
                "body": scenario.oracle,
            }
    return {
        "stages": [{"id": key, "label": label} for key, label in STAGES],
        "labels": KIND_LABELS,
        "tools": harness.catalog,
        "agents": agents,
        "scenario": {
            "id": scenario.id,
            "name": scenario.name,
            "tagline": scenario.tagline,
            "brief": scenario.brief,
            "mission": scenario.mission,
        },
        "model": model_status(),
    }


@app.middleware("http")
async def log_requests(request, call_next):
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        logs.event("http.error", method=request.method, path=request.url.path, ms=round((time.monotonic() - started) * 1000, 1))
        raise
    logs.event(
        "http.request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        ms=round((time.monotonic() - started) * 1000, 1),
    )
    return response


@app.get("/healthz")
def healthz() -> dict:
    return {
        "ok": True,
        "model": model_status()["configured"],
        "queue": run_queue.stats(),
        "runs": len(RUNS),
    }


@app.get("/metrics")
def metrics_view() -> PlainTextResponse:
    return PlainTextResponse(metrics.prometheus(), media_type="text/plain; version=0.0.4")


@app.get("/api/meta", dependencies=[Depends(current_user)])
def meta() -> dict:
    return _meta()


@app.post("/api/runs")
def create_run(body: dict | None = Body(default=None), user: dict = Depends(current_user)) -> dict:
    body = body or {}
    _check_quota(user)
    brief = body.get("brief")
    if isinstance(brief, str) and brief.strip():
        client = OpenAIClient.from_env()
        if client is None:
            raise HTTPException(status_code=400, detail=MISSING)
        try:
            engine = Engine.start_live(brief, model=client, owner=user["username"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        engine = Engine.start(body.get("scenario") or "harbor", owner=user["username"])
    RUNS[engine.id] = engine
    queued = bool(body.get("background"))
    if queued:
        queued = run_queue.submit(engine)
    return {**engine.public_state(), "stepped": False, "queued": queued}


@app.get("/api/runs")
def list_runs(user: dict = Depends(current_user)) -> dict:
    return {"runs": _owned_runs(user)}


@app.post("/api/runs/{run_id}/enqueue")
def enqueue_run(run_id: str, user: dict = Depends(current_user)) -> dict:
    engine = _engine(run_id, user)
    if not run_queue.submit(engine):
        raise HTTPException(status_code=409, detail="这场已经在队列里、正在推进或已结束")
    return engine.public_state()


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, user: dict = Depends(current_user)) -> dict:
    return _engine(run_id, user).public_state()


@app.post("/api/runs/{run_id}/step")
def step_run(run_id: str, user: dict = Depends(current_user)) -> dict:
    with _exclusive(run_id):
        engine = _engine(run_id, user)
        if engine.status == "queued":
            raise HTTPException(status_code=409, detail="这场在队列里，等后台推进")
        return engine.step()


@app.post("/api/runs/{run_id}/reply")
def reply_run(run_id: str, body: dict = Body(), user: dict = Depends(current_user)) -> dict:
    with _exclusive(run_id):
        engine = _engine(run_id, user)
        try:
            answer_live(
                engine,
                str(body.get("question_id") or ""),
                str(body.get("choice") or ""),
                str(body.get("label") or ""),
                str(body.get("rationale") or ""),
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        engine.save()
        return engine.public_state()


@app.post("/api/runs/{run_id}/pause")
def pause_run(run_id: str, body: dict = Body(), user: dict = Depends(current_user)) -> dict:
    with _exclusive(run_id):
        engine = _engine(run_id, user)
        agent_id = str(body.get("agent_id") or "")
        try:
            engine.pause(agent_id, bool(body.get("paused", True)))
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=f"没有这个参与者：{agent_id}") from exc
        engine.save()
        return engine.public_state()


@app.post("/api/runs/{run_id}/arbitrate")
def arbitrate_run(run_id: str, body: dict = Body(), user: dict = Depends(current_user)) -> dict:
    with _exclusive(run_id):
        engine = _engine(run_id, user)
        try:
            resolve_dispute(
                engine,
                str(body.get("dispute_id") or ""),
                str(body.get("choice") or ""),
                str(body.get("label") or ""),
                str(body.get("rationale") or ""),
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        engine.save()
        return engine.public_state()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/styles.css")
def styles() -> FileResponse:
    return FileResponse(WEB / "styles.css", media_type="text/css", headers={"Cache-Control": "no-store"})


@app.get("/app.js")
def script() -> FileResponse:
    return FileResponse(WEB / "app.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})
