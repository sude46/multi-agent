"""角色动作的单一实现：答复裁决、发布方案、写测试、验收与复核。

harbor、菜单场和模型场都从这里取，避免同一段结算逻辑出现三份。
"""

from __future__ import annotations

from helix.intake import IntakeError, apply_answers
from helix.task import evaluate_contract


def answer_questions(box, question_ids: list[str], *, include_ids: bool = False) -> bool:
    """向委托方取口径，写入裁决与卷宗，再答复请示方。"""
    target = (box.current or {}).get("from") or _requester(box)
    asked = box.ask(question_ids)
    if not asked["ok"]:
        box.fail(asked["error"])
        return False
    requirements = box.read("prd", "requirements")
    questions = box.read("prd", "open_questions")
    if not requirements["ok"] or not questions["ok"]:
        box.fail(requirements["error"] or questions["error"])
        return False
    try:
        updated, decisions = apply_answers(
            {"requirements": requirements["data"], "open_questions": questions["data"], "summary": ""},
            asked["data"]["answers"],
        )
    except IntakeError as exc:
        box.fail(str(exc))
        return False
    for decision in decisions:
        recorded = box.record_decision(decision)
        if not recorded["ok"]:
            box.fail(recorded["error"])
            return False
    patched = box.patch(
        "prd",
        {
            "requirements": updated["requirements"],
            "open_questions": updated["open_questions"],
            "summary": updated["summary"],
            "rev_note": updated["rev_note"],
        },
    )
    if not patched["ok"]:
        box.fail(patched["error"])
        return False
    payload = {"decision_ids": [item["id"] for item in decisions]}
    if include_ids:
        payload["question_ids"] = list(question_ids)
    box.emit(
        to=target,
        kind="clarify_reply",
        intent="委托方已答复，裁决已入卷",
        payload=payload,
        refs=[{"decision": item["id"]} for item in decisions],
    )
    return True


def _requester(box) -> str:
    """没有正在处理的那封信时，从时间线里找回最后的请示方。"""
    for item in reversed(box.run.timeline):
        message = item.get("message")
        if not message or message.get("kind") != "clarify" or message.get("to") != box.agent_id:
            continue
        return message["from"]
    producers = box.run.participants.producers_of("prd")
    return producers[0] if producers else box.agent_id


def publish_spec(box, spec: dict, spec_title: str, adr: dict, *, on_gate_error: str = "fail") -> bool:
    """发布领域模型与 ADR，并当场做门禁。通过后才叫醒开发和测试。"""
    published = box.publish("spec", "spec", spec_title, spec)
    if not published["ok"]:
        box.fail(published["error"])
        return False
    recorded = box.publish("adr", "adr", adr["title"], adr)
    if not recorded["ok"]:
        box.fail(recorded["error"])
        return False
    gate = box.gate()
    if not gate["ok"]:
        box.fail(gate["error"])
        return False
    if not gate["data"]["ok"]:
        if on_gate_error == "notify":
            box.scratch["gate_errors"] = gate["data"]["errors"]
            box.notice("门禁未通过")
        else:
            box.fail("门禁未通过：" + "；".join(gate["data"]["errors"]))
        return False
    box.run.gate_ok = True
    box.scratch["waiting"] = []
    for target in box.run.participants.consumers_of("spec"):
        box.emit(
            to=target,
            kind="handoff",
            intent="方案已对齐，可以同时开工",
            payload={"artifact": "spec"},
        )
    return True


def write_tests(box, path: str, source: str, citation: str) -> bool:
    """测试先于代码落盘。这里只写文件，不读代码、不跑 pytest。"""
    written = box.write_code(path, source, marker="write_tests")
    if not written["ok"]:
        box.fail(written["error"])
        return False
    box.scratch["tests_written"] = True
    box.scratch["test_path"] = path
    box.scratch["citation"] = citation
    return True


def publish_verification(box, data: dict, tested_rev: int, citation: str = "") -> None:
    spec = box.run.spec or {}
    body = {
        "passed": data["passed"],
        "failed": data["failed"],
        "exit_code": data["exit_code"],
        "tests": [item["test"] for item in spec.get("mappings") or []],
        "code_rev": tested_rev,
    }
    if citation:
        body["citation"] = citation
    box.publish("verification", "verification", "验收测试结果", body)


def accept(box, report_title: str) -> None:
    tasks = getattr(box.run, "tasks", []) or []
    if tasks:
        errors: list[str] = []
        artifacts = box.run.store.index()
        for task in tasks:
            errors.extend(evaluate_contract(task, artifacts)["errors"])
        if errors:
            box.fail("验收契约未满足：" + "；".join(errors))
            return
    spec = box.run.spec or {}
    clarifications = sum(
        1
        for item in box.run.timeline
        if item.get("type") == "message" and item.get("message", {}).get("kind") == "clarify"
    )
    box.publish(
        "report",
        "report",
        report_title,
        {
            "title": report_title,
            "passed": True,
            "decision_ids": [item["id"] for item in box.run.decisions],
            "clarifications": clarifications,
            "repairs": sum(
                int(value.get("repairs") or 0)
                for value in box.run.scratch.values()
                if isinstance(value, dict)
            ),
            "mappings": len(spec.get("mappings") or []),
            "lesson": box.run.scenario.lesson,
        },
    )
    box.run.status = "accepted"
    box.notice("验收通过")


def return_critique(box, data: dict, summary: str, owner: str) -> None:
    box.emit(
        to=owner,
        kind="critique",
        intent=summary,
        payload={"summary": summary, "failures": data["failed"], "excerpt": data.get("excerpt") or ""},
    )


def settle_tests(box, data: dict, tested_rev: int, *, report_title: str, citation: str = "", summary: str = "") -> None:
    """一次验收的完整结算：记录结果，通过就写报告，不通过只把日志打回开发。"""
    publish_verification(box, data, tested_rev, citation)
    if data["passed"]:
        accept(box, report_title)
        return
    from helix import arbiter

    owner = (box.current or {}).get("from") or (box.run.participants.producers_of("code") or [box.agent_id])[0]
    if arbiter.note_failure(
        box.run,
        data["failed"],
        {"excerpt": data.get("excerpt") or ""},
        agent_id=box.agent_id,
        owner=owner,
    ):
        box.notice("同一组失败重复出现，已转仲裁")
        return
    return_critique(box, data, summary or "验收测试未通过：" + "、".join(data["failed"]), owner)
