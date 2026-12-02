"""评测：把一组委托按固定拍数跑完，记录通过率、拍数、耗时和机制指标。

用例是 `*.md`；同名 `*.json` 可以放 `answers`（预填请示）、`faults`（失败注入）、
`oracle`（外部断言）和 `expect`（检查项）。
评测不替模型做决定，也不交互；没有预填答案的请示就算「停在待答复」。

`accepted` 只说明模型自己写的测试通过了。`oracle` 另起进程，用固定用例直接调用
模型写的 src，结果记成 `oracle_passed`；`expect.oracle` 为真时，它才算通过。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from helix.engine import Engine
from helix.live import answer_live, open_questions


def _load_case(path: Path) -> dict:
    meta = {}
    side = path.with_suffix(".json")
    if side.exists():
        meta = json.loads(side.read_text(encoding="utf-8"))
    return {"name": path.stem, "brief": path.read_text(encoding="utf-8").strip(), "meta": meta}


def _telemetry(engine) -> dict:
    state = engine.public_state()
    timeline = state.get("timeline") or []
    traces = [entry for item in timeline for entry in item.get("trace") or []]
    kinds = [item["message"].get("kind") for item in timeline if item.get("message")]
    reads = [entry for entry in traces if entry.get("tool") == "artifact.read"]
    revs = {item.get("id"): int(item.get("rev") or 0) for item in state.get("artifacts") or []}
    sent = getattr(engine, "sent_kinds", {}) or {}
    return {
        "questions": max(kinds.count("clarify"), int(sent.get("clarify", 0))),
        "decisions": len(state.get("decisions") or []),
        "critiques": max(kinds.count("critique"), int(sent.get("critique", 0))),
        "gate_ok": bool(state.get("gate_ok")),
        "reads": sum(1 for entry in reads if entry.get("ok")),
        "read_denied": sum(1 for entry in reads if not entry.get("ok")),
        "max_read_marks": max(
            [int((entry.get("summary") or {}).get("marks") or 0) for entry in reads],
            default=0,
        ),
        "test_runs": sum(1 for entry in traces if entry.get("tool") == "test.run"),
        "code_revs": revs.get("code", 0),
        "republishes": sum(max(0, rev - 1) for rev in revs.values()),
    }


def _check(row: dict, expect: dict | None) -> list[str]:
    """按用例声明的期望检查这一轮，只报告偏差，不改状态。"""
    if not expect:
        return []
    problems = []
    if expect.get("status") and row["status"] != expect["status"]:
        problems.append(f"状态应为 {expect['status']}，实际 {row['status']}")
    if expect.get("clarify") and row["questions"] < 1:
        problems.append("没有先请示")
    if expect.get("no_clarify") and row["questions"]:
        problems.append("不应请示")
    if expect.get("oracle") and row.get("oracle_passed") is not True:
        detail = "；".join(row.get("oracle_failures") or []) or row.get("oracle_reason") or "没有外部断言结果"
        problems.append("外部断言未通过：" + detail)
    if "max_beats" in expect and row["beats"] > int(expect["max_beats"]):
        problems.append(f"超过 {expect['max_beats']} 拍")
    if "max_read_marks" in expect and row["max_read_marks"] > int(expect["max_read_marks"]):
        problems.append(f"单次读取超过 {expect['max_read_marks']} 刻度")
    for key, label in (
        ("min_decisions", "裁决"),
        ("min_critiques", "复核"),
        ("min_test_runs", "测试执行"),
        ("min_code_revs", "代码版本"),
        ("min_reads", "工件读取"),
    ):
        if key in expect:
            field = key[len("min_"):]
            if row[field] < int(expect[key]):
                problems.append(f"{label}少于 {expect[key]}")
    return problems


def run_case(
    brief: str,
    max_beats: int = 12,
    make_engine=None,
    questions=None,
    answers: dict | None = None,
    faults: dict | None = None,
    oracle: dict | None = None,
    expect: dict | None = None,
    relaxed: bool = False,
) -> dict:
    """跑一段委托，返回状态、拍数、耗时、机制指标和期望检查。"""
    if make_engine is None:
        engine = Engine.start_live(brief, faults=faults, relaxed=relaxed)
    else:
        engine = make_engine(brief)
        if faults and hasattr(engine, "faults"):
            engine.faults.update(faults)
    if getattr(engine, "model", None) is None:
        return {
            "status": "no_model",
            "beats": 0,
            "seconds": 0.0,
            "reason": "没有模型",
            "questions": 0,
            "decisions": 0,
            "critiques": 0,
            "gate_ok": False,
            "reads": 0,
            "read_denied": 0,
            "max_read_marks": 0,
            "test_runs": 0,
            "code_revs": 0,
            "checks": [],
            "checked": False,
            "oracle_attempted": False,
            "oracle_passed": None,
            "oracle_checked": 0,
            "oracle_failures": [],
            "oracle_reason": "没有模型",
            "run_id": getattr(engine, "id", ""),
            "workdir": str(getattr(engine, "workdir", "")),
        }
    ask = questions or open_questions
    started = time.perf_counter()
    status = "failed"
    reason = ""
    raised = 0
    try:
        while engine.status not in ("accepted", "failed") and engine.beat_no < max_beats:
            pending = ask(engine)
            raised += len(pending)
            for question in pending:
                qid = question.get("question_id") or question.get("id")
                preset = (answers or {}).get(qid) or (answers or {}).get("*")
                if preset is None:
                    raise ValueError(f"停在待答复：{qid}")
                answer_live(engine, qid, *preset)
            engine.beat()
        state = engine.public_state()
        status = state["status"]
        reason = state.get("reason") or ""
        if status not in ("accepted", "failed"):
            status = "failed"
            reason = "超过最大节拍"
    except ValueError as exc:
        status = "blocked"
        reason = str(exc)
    except Exception as exc:  # 模型返回坏形状、外部命令失败等，都记成这一轮的失败
        status = "error"
        reason = f"{type(exc).__name__}: {exc}"
    finally:
        seconds = round(time.perf_counter() - started, 1)
    row = {
        "status": status,
        "beats": engine.beat_no,
        "seconds": seconds,
        "reason": reason,
        "run_id": getattr(engine, "id", ""),
        "workdir": str(getattr(engine, "workdir", "")),
        "checked": bool(expect),
    }
    row.update(_telemetry(engine))
    # 请示可能在收拍前就被预填答复，时间线里只剩答复；用真正挂起过的数量兜住。
    row["questions"] = max(row["questions"], raised)
    row["oracle_attempted"] = oracle is not None
    if oracle is not None:
        row.update(_oracle(engine, oracle))
    row["checks"] = _check(row, expect)
    return row


def _oracle(engine, spec: dict) -> dict:
    """外部断言在另一个进程里跑，模型代码崩了或死循环都不影响评测本身。"""
    from helix.oracle import check

    workdir = getattr(engine, "workdir", None)
    if workdir is None:
        return {"oracle_passed": False, "oracle_checked": 0, "oracle_failures": [], "oracle_reason": "没有工作目录"}
    try:
        result = check(workdir, spec)
    except Exception as exc:
        return {
            "oracle_passed": False,
            "oracle_checked": 0,
            "oracle_failures": [],
            "oracle_reason": f"{type(exc).__name__}: {exc}",
        }
    return {
        "oracle_passed": bool(result.get("passed")),
        "oracle_checked": int(result.get("checked") or 0),
        "oracle_failures": list(result.get("failures") or []),
        "oracle_reason": result.get("reason") or "",
    }


def evaluate(suite, runs: int = 1, max_beats: int = 12, only=None, make_engine=None, questions=None, relaxed: bool = False) -> list[dict]:
    """按文件名顺序跑一个目录下的委托，每段重复 runs 次。"""
    paths = sorted(Path(suite).glob("*.md"))
    wanted = set(only or [])
    rows = []
    for path in paths:
        if wanted and path.stem not in wanted:
            continue
        case = _load_case(path)
        meta = case["meta"]
        for index in range(runs):
            row = run_case(
                case["brief"],
                max_beats=max_beats,
                make_engine=make_engine,
                questions=questions,
                answers=meta.get("answers"),
                faults=meta.get("faults"),
                oracle=meta.get("oracle"),
                expect=meta.get("expect"),
                relaxed=relaxed,
            )
            row.update({"case": case["name"], "run": index + 1})
            rows.append(row)
    return rows


def summary(rows: list[dict]) -> dict:
    total = len(rows)
    accepted = sum(1 for row in rows if row["status"] == "accepted")
    checked = [row for row in rows if row.get("checked")]
    oracle_rows = [
        row for row in rows if row.get("oracle_attempted") and row.get("status") != "no_model"
    ]
    return {
        "accepted": accepted,
        "total": total,
        "avg_beats": round(sum(row["beats"] for row in rows) / total, 1) if total else 0.0,
        "avg_seconds": round(sum(row["seconds"] for row in rows) / total, 1) if total else 0.0,
        "checked": len(checked),
        "checks_ok": sum(1 for row in checked if not row["checks"]),
        "oracle_checked": len(oracle_rows),
        "oracle_ok": sum(1 for row in oracle_rows if row.get("oracle_passed")),
    }
