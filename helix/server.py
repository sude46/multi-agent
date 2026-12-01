"""本地调度台。"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from helix.engine import STAGES, Engine
from helix.harness import load_harness
from helix.protocol import KIND_LABELS
from helix.scenario import ROOT, load_scenario
from helix.skillbook import REGISTRY

WEB = ROOT / "web"
app = FastAPI(title="弦枢 Helix")
RUNS: dict[str, Engine] = {}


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
    }


@app.get("/api/meta")
def meta() -> dict:
    return _meta()


@app.post("/api/runs")
def create_run() -> dict:
    engine = Engine.start()
    RUNS[engine.id] = engine
    return {**engine.public_state(), "stepped": False}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    engine = RUNS.get(run_id)
    if engine is None:
        raise HTTPException(status_code=404, detail="没有这场运行")
    return engine.public_state()


@app.post("/api/runs/{run_id}/step")
def step_run(run_id: str) -> dict:
    engine = RUNS.get(run_id)
    if engine is None:
        raise HTTPException(status_code=404, detail="没有这场运行")
    return engine.step()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/styles.css")
def styles() -> FileResponse:
    return FileResponse(WEB / "styles.css", media_type="text/css", headers={"Cache-Control": "no-store"})


@app.get("/app.js")
def script() -> FileResponse:
    return FileResponse(WEB / "app.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})
