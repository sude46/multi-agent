"""菜单场的一拍只做一件事：读、写、发信或把任务交给编码代理。

共用动作在 helix/actions.py，这里只保留菜单场自己的取稿与委托部分。
"""

from __future__ import annotations

from helix import actions
from helix.protocol import ProtocolError


def perform(engine, box, decision: dict, env: dict) -> None:
    step = _step(engine, decision["step_id"])
    if not step.get("repeat"):
        used = box.scratch.setdefault("used", [])
        if step["id"] not in used:
            used.append(step["id"])
    action = decision["action"]
    try:
        if action == "publish_prd":
            _publish_prd(box, step)
        elif action == "answer":
            actions.answer_questions(box, list(env["payload"]["question_ids"]))
        elif action == "clarify":
            _clarify(box)
        elif action == "specify":
            actions.publish_spec(
                box,
                step["spec"],
                step.get("spec_title") or "领域模型",
                step["adr"],
            )
        elif action == "write_tests":
            _write_tests(box, step)
        elif action == "delegate":
            _delegate(box, env)
        elif action == "run_tests":
            _run_tests(box, step)
        else:
            box.fail(f"菜单里没有这个动作：{action}")
    except ProtocolError as exc:
        engine.status = "failed"
        engine.reason = str(exc)
        box.trace.append({"tool": "protocol", "ok": False, "summary": {"error": str(exc)}, "cost": 0})


def _step(engine, step_id: str) -> dict:
    for step in engine.scenario.brain_steps:
        if step["id"] == step_id:
            return step
    raise KeyError(step_id)


def _publish_prd(box, step: dict) -> None:
    prd = step["prd"]
    for req in prd["requirements"]:
        anchor = req.get("anchor") or ""
        if anchor not in box.scenario.brief:
            box.fail(f"需求 {req.get('id')} 的原句不在委托书里")
            return
    published = box.publish("prd", "prd", step.get("title") or "需求卷宗", prd)
    if not published["ok"]:
        box.fail(published["error"])
        return
    blocked = sum(1 for item in prd["requirements"] if item["status"] != "confirmed")
    for target in box.run.participants.consumers_of("prd"):
        box.emit(
            to=target,
            kind="handoff",
            intent=f"需求卷宗已入卷，仍有 {blocked} 条被不可逆问题挡住",
            payload={"artifact": "prd", "blocked": blocked},
        )


def _clarify(box) -> None:
    pending = [item for item in box.run.questions if not item.get("resolved")]
    if not pending:
        box.fail("没有待请示的问题")
        return
    box.scratch["clarified"] = True
    askers = box.run.participants.tool_holders("stakeholder.ask")
    if not askers:
        box.fail("没有能向委托方取口径的角色")
        return
    box.emit(
        to=askers[0],
        kind="clarify",
        intent="这些不可逆口径还没有裁决",
        payload={
            "question_ids": [item["id"] for item in pending],
            "questions": pending,
        },
        expects={"kind": "clarify_reply"},
    )


def _write_tests(box, step: dict) -> None:
    traced = box.search("追溯矩阵")
    if not traced["ok"] or "追溯矩阵" not in traced["data"]["excerpt"]:
        box.fail("无法读取追溯知识")
        return
    source = (box.scenario.recorded / step["source"]).read_text(encoding="utf-8")
    actions.write_tests(box, step["path"], source, traced["data"]["id"])


def _delegate(box, env: dict) -> None:
    payload = env.get("payload") or {}
    arbitrated = bool(payload.get("arbitrated"))
    if env.get("kind") == "critique" or arbitrated:
        done = box.scratch.get("repairs", 0)
        if done >= 1:
            box.fail("修复一轮后仍然失败")
            return
        box.scratch["repairs"] = done + 1
    spec = box.read("spec")
    if not spec["ok"]:
        box.fail(spec["error"])
        return
    failures = []
    excerpt = ""
    if env.get("kind") == "critique" or arbitrated:
        failures = list(payload.get("failures") or [])
        excerpt = payload.get("excerpt") or ""
        if arbitrated and not failures:
            failures = [str(payload.get("label") or "仲裁裁决")]
    task = {
        "instruction": "在当前工作目录实现方案。只提交 src/ 下的文件。不要自己宣布验收。",
        "spec": spec["data"],
        "failures": failures,
        "excerpt": excerpt,
    }
    try:
        written = box.delegate(task)
    except Exception as exc:  # 编码代理的失败要留在这一拍，而不是变成港记模板
        box.fail(f"编码代理没有交回代码：{exc}")
        return
    if not written["ok"]:
        box.fail(written["error"])
        return
    published = box.publish(
        "code",
        "code",
        "编码代理交回的实现",
        {
            "path": written["data"]["paths"][0],
            "coder": written["data"]["coder"],
            "failures": failures,
        },
    )
    if not published["ok"]:
        box.fail(published["error"])
        return
    targets = box.run.participants.consumers_of("code")
    if not targets:
        box.fail("没有声明消费 code 的角色")
        return
    for target in targets:
        box.emit(
            to=target,
            kind="handoff",
            intent=(
                "编码代理已交回实现"
                if not failures
                else "编码代理已按复核改了一稿"
            ),
            payload={"artifact": "code", "repaired": bool(failures), "rev": published["data"]["rev"]},
        )


def _run_tests(box, step: dict) -> None:
    code = box.run.store.items.get("code")
    if code is None:
        box.fail("代码还不存在，不能跑测试")
        return
    path = step.get("test_path") or box.scratch.get("test_path") or "tests/test_split.py"
    tested_rev = int(code["rev"])
    result = box.run_tests(path)
    if not result["ok"]:
        box.fail(result["error"])
        return
    box.scratch["last_code_rev"] = tested_rev
    actions.settle_tests(
        box,
        result["data"],
        tested_rev,
        report_title=step.get("report_title") or "分账验收报告",
        citation=box.scratch.get("citation", ""),
    )
