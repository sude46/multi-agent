"""弦枢命令行。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from helix import evaluate as evaluator
from helix.engine import Engine
from helix.live import answer_live, open_questions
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


def resume_run(run_id: str, workdir: str | None = None, max_beats: int | None = None, no_play: bool = False) -> int:
    """从 run.db 恢一场运行，默认继续跑到验收或上限。"""
    try:
        engine = Engine.resume(run_id, workdir=Path(workdir) if workdir else None)
    except (FileNotFoundError, RuntimeError) as exc:
        print(exc)
        return 2
    if max_beats:
        engine.scenario.max_beats = max_beats
    state = engine.public_state()
    print(f"{state['id']}  {state['status']}  阶段={state['stage']}  拍数={engine.beat_no}")
    if no_play or state["status"] in ("accepted", "failed"):
        return 0 if state["status"] == "accepted" else 1
    state = engine.play()
    names = {agent["id"]: agent["name"] for agent in state["agents"]}
    for beat in state["beats"]:
        parts = []
        for lane in beat["lanes"]:
            if lane["agent"] == "conductor" and lane["action"] == "idle":
                continue
            parts.append(f"{names.get(lane['agent'], lane['agent'])}:{lane['action']}")
        print(f"第{beat['beat']}拍  " + "  ".join(parts))
    print()
    _print_timeline(state)
    print(f"\n{state['status']}  阶段={state['stage']}  {state.get('reason', '')}")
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


def _print_beat(state: dict, beat: dict) -> None:
    names = {agent["id"]: agent["name"] for agent in state.get("agents") or []}
    parts = [
        f"{names.get(lane['agent'], lane['agent'])}:{lane['action']}"
        for lane in beat["lanes"]
        if lane["action"] != "idle"
    ]
    print(f"第{beat['beat']}拍  " + ("  ".join(parts) or "全员空转"))


def _ask_answer(question: dict, ask=input) -> tuple[str, str, str]:
    print(f"待答复 {question['question_id']}：{question.get('prompt') or question.get('intent') or ''}")
    choice = str(ask("  选择 > ")).strip()
    label = str(ask("  口径 > ")).strip()
    rationale = str(ask("  理由 > ")).strip()
    if not (choice and label and rationale):
        raise ValueError("答复要写明选择、口径和理由")
    return choice, label, rationale


def _parse_answers(items) -> dict:
    parsed = {}
    for raw in items or []:
        qid, sep, rest = str(raw).partition("=")
        parts = [part.strip() for part in rest.split("|")]
        if not sep or not qid.strip() or len(parts) != 3 or not all(parts):
            raise ValueError(f"--answer 要写成 Q1=选择|口径|理由：{raw}")
        parsed[qid.strip()] = (parts[0], parts[1], parts[2])
    return parsed


def _drive(engine, answers: dict, ask=input, max_beats: int = 16) -> dict:
    """一拍一拍推，遇到待答复就先问人；模型自己做决定，内核只负责推进。"""
    while engine.status not in ("accepted", "failed") and engine.beat_no < max_beats:
        for question in open_questions(engine):
            qid = question["question_id"]
            choice = answers.get(qid)
            if choice is None:
                choice = _ask_answer(question, ask)
            answer_live(engine, qid, *choice)
            print(f"  答复 {qid}：{choice[1]}")
        state = engine.beat()
        if state.get("stepped") and state.get("beat"):
            _print_beat(state, state["beats"][-1])
    state = engine.public_state()
    if state["status"] not in ("accepted", "failed"):
        engine.status = "failed"
        engine.reason = "超过最大节拍"
        engine.save()
        state = engine.public_state()
    return state


def run_live(brief: str, max_beats: int = 16, answers: dict | None = None) -> int:
    """用模型跑一段新委托；没配模型就拒绝开场。"""
    engine = Engine.start_live(brief)
    if engine.model is None:
        print(MISSING)
        return 2
    config = getattr(engine.model, "config", None)
    if config is not None:
        print(f"模型：{config.model} @ {config.base_url}")
    print(f"运行：{engine.id}  工作目录：{engine.workdir}")
    try:
        state = _drive(engine, answers or {}, max_beats=max_beats)
    except (ValueError, EOFError) as exc:
        engine.save()
        print(f"\n停在待答复：{exc}")
        return 2
    print()
    _print_timeline(state)
    print(f"\n{state['status']}  阶段={state['stage']}  拍数={engine.beat_no}  {state.get('reason', '')}")
    return 0 if state["status"] == "accepted" else 1


def run_eval(suite: str, runs: int = 1, max_beats: int = 12, only: list[str] | None = None, relaxed: bool = False) -> int:
    """跑一个评测集，按用例和轮次记录结果。"""
    rows = evaluator.evaluate(suite, runs=runs, max_beats=max_beats, only=only, relaxed=relaxed)
    if not rows:
        print(f"{suite} 里没有委托")
        return 2
    print(f"{'用例':<16}{'轮次':>4}  {'状态':<8}{'拍数':>4}{'耗时':>7}{'问':>3}{'修':>3}{'读':>3}{'正':>4}  检查")
    for row in rows:
        checks = "；".join(row["checks"]) or "ok"
        mark = "ok" if row.get("oracle_passed") else ("×" if row.get("oracle_attempted") else "-")
        print(
            f"{row['case']:<16}{row['run']:>4}  {row['status']:<8}"
            f"{row['beats']:>4}{row['seconds']:>7}{row['questions']:>3}{row['critiques']:>3}{row['reads']:>3}{mark:>4}  {checks}"
        )
    stats = evaluator.summary(rows)
    print(f"\n通过 {stats['accepted']}/{stats['total']}  平均 {stats['avg_beats']} 拍  {stats['avg_seconds']} 秒")
    if stats["checked"]:
        print(f"期望 {stats['checks_ok']}/{stats['checked']} 命中")
    if stats["oracle_checked"]:
        print(f"外部断言 {stats['oracle_ok']}/{stats['oracle_checked']} 通过")
    folder = ROOT / "workspace" / "evals"
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    report.write_text(
        json.dumps(
            {"suite": suite, "runs": runs, "max_beats": max_beats, "relaxed": relaxed, "summary": stats, "rows": rows},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"报告：{report}")
    if any(row["status"] == "no_model" for row in rows):
        return 2
    clean = (
        stats["accepted"] == stats["total"]
        and stats["checks_ok"] == stats["checked"]
        and stats["oracle_ok"] == stats["oracle_checked"]
    )
    return 0 if clean else 1


def run_dispute(
    scenario: str = "dispute",
    choice: str = "按测试口径修复",
    label: str = "以验收测试为准",
    rationale: str = "测试是委托方接受的验收标准。",
) -> int:
    """跑到冲突出现，人工裁决一次，再把任务送回负责人直到验收。"""
    from helix import arbiter

    engine = Engine.start(scenario, workdir=ROOT / "workspace" / f"dispute-{scenario}", clean=True)
    opened = None
    while engine.status not in ("accepted", "failed") and engine.beat_no < engine.scenario.max_beats:
        engine.beat()
        opened = next(iter(arbiter.open_items(engine)), None)
        if opened:
            break
    if not opened:
        state = engine.public_state()
        print(f"没有出现冲突：{state['status']}  阶段={state['stage']}")
        return 1
    print(f"冲突 {opened['id']}：{opened['summary']}")
    print(f"当事角色：{'、'.join(opened['parties'])}  负责人：{opened.get('owner')}")
    arbiter.resolve(engine, opened["id"], choice, label, rationale)
    print(f"裁决：{choice}（{label}）")
    while engine.status not in ("accepted", "failed") and engine.beat_no < engine.scenario.max_beats:
        engine.beat()
    state = engine.public_state()
    decisions = "；".join(f"{item['id']}={item['label']}" for item in state["decisions"])
    print(f"\n{state['status']}  阶段={state['stage']}  拍数={engine.beat_no}")
    print(f"裁决记录：{decisions or '-'}")
    return 0 if state["status"] == "accepted" else 1


def serve(port: int, host: str = "127.0.0.1") -> None:
    import uvicorn

    from helix import logs
    from helix.scenario import ROOT
    from helix.server import RUNS
    from helix.worker import queue as run_queue

    logs.configure()
    for engine in run_queue.recover(ROOT / "workspace"):
        RUNS[engine.id] = engine
    uvicorn.run("helix.server:app", host=host, port=port, reload=False)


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
    live_parser = sub.add_parser("live", help="用模型跑一段新委托")
    live_parser.add_argument("--brief", required=True, help="委托原文")
    live_parser.add_argument("--max-beats", type=int, default=16, dest="max_beats")
    live_parser.add_argument("--answer", action="append", default=[], metavar="Q1=选择|口径|理由")
    eval_parser = sub.add_parser("eval", help="跑评测集并记录通过率")
    eval_parser.add_argument("--suite", default="evals/basic")
    eval_parser.add_argument("--runs", type=int, default=1)
    eval_parser.add_argument("--max-beats", type=int, default=12, dest="max_beats")
    eval_parser.add_argument("--only", action="append", default=[], help="只跑指定用例名")
    eval_parser.add_argument("--relaxed", action="store_true", help="关闭工件归属与重复动作约束")
    serve_parser = sub.add_parser("serve", help="打开调度台")
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument("--host", default="127.0.0.1", help="监听地址；容器里用 0.0.0.0")
    dispute_parser = sub.add_parser("dispute", help="跑一场冲突并人工裁决")
    dispute_parser.add_argument("--scenario", default="dispute")
    dispute_parser.add_argument("--choice", default="按测试口径修复")
    dispute_parser.add_argument("--label", default="以验收测试为准")
    dispute_parser.add_argument("--rationale", default="测试是委托方接受的验收标准。")
    resume_parser = sub.add_parser("resume", help="从 SQLite 快照继续一场运行")
    resume_parser.add_argument("run_id")
    resume_parser.add_argument("--workdir", default=None, help="自定义运行目录")
    resume_parser.add_argument("--max-beats", type=int, default=None, dest="max_beats")
    resume_parser.add_argument("--no-play", action="store_true", help="只恢复并打印状态，不继续推进")
    sub.add_parser("doctor", help="检查模型连通性")
    sub.add_parser("runs", help="列出已落盘的运行")
    args = parser.parse_args()
    if args.command == "run":
        raise SystemExit(run_once(args.scenario))
    if args.command == "graph":
        raise SystemExit(run_graph(args.scenario))
    if args.command == "live":
        try:
            answers = _parse_answers(args.answer)
        except ValueError as exc:
            print(exc)
            raise SystemExit(2)
        raise SystemExit(run_live(args.brief, args.max_beats, answers))
    if args.command == "eval":
        raise SystemExit(run_eval(args.suite, args.runs, args.max_beats, args.only, args.relaxed))
    if args.command == "runs":
        raise SystemExit(list_runs())
    if args.command == "resume":
        raise SystemExit(resume_run(args.run_id, args.workdir, args.max_beats, args.no_play))
    if args.command == "dispute":
        raise SystemExit(run_dispute(args.scenario, args.choice, args.label, args.rationale))
    if args.command == "doctor":
        raise SystemExit(doctor())
    serve(args.port, args.host)


if __name__ == "__main__":
    main()
