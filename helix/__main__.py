"""弦枢命令行。"""

from __future__ import annotations

import argparse
import json
import sys

from helix.engine import Engine
from helix.model_client import MISSING, ModelConfig, OpenAIClient, probe
from helix.protocol import KIND_LABELS
from helix.scenario import ROOT


def _configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _print_timeline(state: dict) -> None:
    for item in state["timeline"]:
        if item["type"] == "notice":
            print(f"  · {item['message']['intent']}")
            continue
        message = item.get("message")
        if item["type"] != "message" or not message:
            continue
        label = KIND_LABELS.get(message["kind"], message["kind"])
        skill = item.get("skill") or "-"
        print(f"{message['id']}  {message['from']} → {message['to']}  [{label}]  {message['intent']}  （{skill}）")


def run_once(scenario: str) -> int:
    engine = Engine.start(scenario, workdir=ROOT / "workspace" / f"cli-{scenario}", clean=True)
    state = engine.play()
    names = {agent["id"]: agent["name"] for agent in state["agents"]}
    for beat in state["beats"]:
        parts = []
        for lane in beat["lanes"]:
            if lane["agent"] == "conductor" and lane["action"] == "idle":
                continue
            label = names.get(lane["agent"], lane["agent"])
            parts.append(f"{label}:{lane['action']}")
        print(f"第{beat['beat']}拍  " + "  ".join(parts))
    print()
    _print_timeline(state)
    print(f"\n{state['status']}  阶段={state['stage']}  {state.get('reason', '')}")
    return 0 if state["status"] == "accepted" else 1


def run_graph(scenario: str) -> int:
    """同一场场景，改走 LangGraph 的 StateGraph；每个 Agent 是图上独立节点。"""
    try:
        from helix.framework.langgraph_runner import describe_graph, run_scenario
    except ImportError as error:
        print(f"没有装 LangGraph：{error}")
        print("先运行 py -3 -m pip install langgraph")
        return 2
    engine = Engine.start(scenario, workdir=ROOT / "workspace" / f"graph-{scenario}", clean=True)
    print(describe_graph(engine))
    print()
    names = {agent["id"]: agent["name"] for agent in engine.public_state()["agents"]}
    cursor = {"beat": 0}

    def on_step(node: str, delta: dict) -> None:
        delta = delta or {}
        if node == "open_beat":
            cursor["beat"] = delta.get("beat", cursor["beat"])
            print(f"第{cursor['beat']}拍  ", end="")
            return
        if node == "close_beat":
            print()
            return
        lane = delta.get("lane")
        if not lane:
            return
        label = names.get(lane["agent"], lane["agent"])
        print(f"{label}:{lane['action']}", end="  ")

    run_scenario(engine=engine, on_step=on_step)
    state = engine.public_state()
    print()
    _print_timeline(state)
    print(
        f"\n{state['status']}  阶段={state['stage']}  拍数={len(engine.beats)}  {state.get('reason', '')}"
    )
    return 0 if state["status"] == "accepted" else 1


def list_runs(limit: int = 20) -> int:
    """列出工作目录里已落盘的运行。每拍都会写一次 run.json。"""
    entries = []
    for path in (ROOT / "workspace").glob("*/run.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        state = payload.get("state") or {}
        scenario = state.get("scenario") or {}
        entries.append(
            (
                payload.get("saved_at") or "",
                path.parent.name,
                scenario.get("name") or scenario.get("id") or "",
                state.get("status") or "",
                len(state.get("beats") or []),
                state.get("stage") or "",
            )
        )
    if not entries:
        print("还没有落盘的运行")
        return 0
    entries.sort(reverse=True)
    print(f"{'运行':<18}{'场景':<8}{'状态':<10}{'拍数':>4}  {'阶段':<8}保存时间")
    for saved, run_id, name, status, beats, stage in entries[:limit]:
        print(f"{run_id:<18}{name:<8}{status:<10}{beats:>4}  {stage:<8}{saved}")
    return 0


def serve(port: int) -> None:
    import uvicorn

    uvicorn.run("helix.server:app", host="127.0.0.1", port=port, reload=False)


def doctor() -> int:
    config = ModelConfig.from_env()
    if config is None:
        print(MISSING)
        return 2
    result = probe(OpenAIClient(config))
    if not result["ok"]:
        print(f"模型连不上：{result['error']}")
        return 1
    print(f"模型可用：{config.model} @ {config.base_url}")
    print(f"回复：{result['reply']}")
    return 0


def main() -> None:
    _configure_stdout()
    parser = argparse.ArgumentParser(description="弦枢 Helix")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="从委托跑到验收")
    run_parser.add_argument("--scenario", default="harbor", help="harbor 或 tab")
    graph_parser = sub.add_parser("graph", help="用 LangGraph 图跑同一场场景")
    graph_parser.add_argument("--scenario", default="harbor", help="harbor 或 tab")
    serve_parser = sub.add_parser("serve", help="打开调度台")
    serve_parser.add_argument("--port", type=int, default=8765)
    sub.add_parser("doctor", help="检查模型连通性")
    sub.add_parser("runs", help="列出已落盘的运行")
    args = parser.parse_args()
    if args.command == "run":
        raise SystemExit(run_once(args.scenario))
    if args.command == "graph":
        raise SystemExit(run_graph(args.scenario))
    if args.command == "runs":
        raise SystemExit(list_runs())
    if args.command == "doctor":
        raise SystemExit(doctor())
    serve(args.port)


if __name__ == "__main__":
    main()
