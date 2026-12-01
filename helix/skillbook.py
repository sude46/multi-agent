"""五个角色的回合程序。工具、额度和知识边界由 harness 执行，不由这里放行。"""

from __future__ import annotations

from helix.domain.harbor import DomainError
from helix.intake import IntakeError, apply_answers, initial_prd

REGISTRY: dict[str, object] = {}


def skill(name: str):
    def wrap(fn):
        REGISTRY[name] = fn
        return fn

    return wrap


@skill("conduct")
def conduct(env, pack, box, skill_def) -> None:
    del env, pack, skill_def
    if box.scratch.get("pinned"):
        return
    published = box.publish("brief", "brief", "北港渔协委托书", {"text": box.scenario.brief, "summary": box.scenario.tagline})
    if not published["ok"]:
        box.fail(published["error"])
        return
    mission = box.pin("mission", box.scenario.mission)
    discipline = box.pin("discipline", "不可逆口径未裁决前，不得在方案或代码里擅自假设。")
    if not mission["ok"] or not discipline["ok"]:
        box.fail("使命没有钉上")
        return
    box.scratch["pinned"] = True


@skill("elicit")
def elicit(env, pack, box, skill_def) -> None:
    del env, pack, skill_def
    rubric = box.search("验收标准")
    discipline = box.search("不可逆")
    if not rubric["ok"] or not discipline["ok"]:
        box.fail("无法读取需求质量知识")
        return
    prd = initial_prd(box.scenario.data, box.domain.glossary(), [rubric["data"]["id"], discipline["data"]["id"]])
    published = box.publish("prd", "prd", "港记需求卷宗", prd)
    if not published["ok"]:
        box.fail(published["error"])
        return
    box.pin("boundary", "待裁决的需求保持阻塞，不能当成默认政策。")
    blocked = sum(1 for item in prd["requirements"] if item["status"] != "confirmed")
    box.emit(
        to="architect",
        kind="handoff",
        intent=f"需求卷宗已入卷，仍有 {blocked} 条被不可逆问题挡住",
        payload={"artifact": "prd", "rev": published["data"]["rev"], "blocked": blocked},
    )


@skill("answer_clarify")
def answer_clarify(env, pack, box, skill_def) -> None:
    del pack, skill_def
    question_ids = list(env["payload"]["question_ids"])
    asked = box.ask(question_ids)
    if not asked["ok"]:
        box.fail(asked["error"])
        return
    requirements = box.read("prd", "requirements")
    questions = box.read("prd", "open_questions")
    if not requirements["ok"] or not questions["ok"]:
        box.fail(requirements["error"] or questions["error"])
        return
    try:
        updated, decisions = apply_answers(
            {"requirements": requirements["data"], "open_questions": questions["data"], "summary": ""},
            asked["data"]["answers"],
        )
    except IntakeError as exc:
        box.fail(str(exc))
        return
    for decision in decisions:
        recorded = box.record_decision(decision)
        if not recorded["ok"]:
            box.fail(recorded["error"])
            return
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
        return
    box.emit(
        to="architect",
        kind="clarify_reply",
        intent="委托方已答复，裁决已入卷",
        payload={"decision_ids": [item["id"] for item in decisions], "question_ids": question_ids},
        refs=[{"decision": item["id"]} for item in decisions],
    )


@skill("architect_turn")
def architect_turn(env, pack, box, skill_def) -> None:
    del skill_def
    blocked = [item for item in pack["requirement_index"] if item["status"] != "confirmed"]
    if blocked:
        if box.scratch.get("clarified"):
            box.fail("已经请示过一次，不能反复追问")
            return
        question_ids: list[str] = []
        for item in blocked:
            for qid in item.get("blocks") or []:
                if qid not in question_ids:
                    question_ids.append(qid)
        box.scratch["clarified"] = True
        box.scratch["waiting"] = question_ids
        box.emit(
            to="analyst",
            kind="clarify",
            intent="方案开工前，这些不可逆口径还没有裁决",
            payload={"question_ids": question_ids, "note": "这些选择会写进不变量，我不能在方案里假设。"},
            expects={"kind": "clarify_reply"},
        )
        return
    if env["kind"] == "critique" and box.scratch.get("spec_rebuilt"):
        box.fail("方案修订一次后仍未通过门禁")
        return
    if env["kind"] == "critique":
        box.scratch["spec_rebuilt"] = True
    if box.scratch.get("gate_errors"):
        if box.scratch.get("spec_rebuilt"):
            box.fail("方案修订一次后仍未通过门禁")
            return
        box.scratch["spec_rebuilt"] = True
    capacity = box.search("登记时预占")
    explain = box.search("原因码")
    if not capacity["ok"] or "登记时预占" not in capacity["data"]["excerpt"]:
        box.fail("无法引用库容知识")
        return
    if not explain["ok"] or "原因码" not in explain["data"]["excerpt"]:
        box.fail("无法引用可解释性知识")
        return
    requirements = box.read("prd", "requirements")
    if not requirements["ok"]:
        box.fail(requirements["error"])
        return
    try:
        spec, adr = box.domain.build_spec(
            requirements["data"],
            pack["decisions"],
            capacity["data"]["excerpt"],
            explain["data"]["excerpt"],
            box.scenario.capacity_kg,
        )
    except DomainError as exc:
        box.fail(str(exc))
        return
    if not box.publish("spec", "spec", "港记领域模型", spec)["ok"]:
        box.fail("领域模型没有入卷")
        return
    if not box.publish("adr", "adr", adr["title"], adr)["ok"]:
        box.fail("架构裁决没有入卷")
        return
    gate = box.gate()
    if not gate["ok"]:
        box.fail(gate["error"])
        return
    if not gate["data"]["ok"]:
        box.scratch["gate_errors"] = gate["data"]["errors"]
        box.notice("门禁未通过")
        return
    box.run.gate_ok = True
    box.scratch["waiting"] = []
    for target in ("implementer", "verifier"):
        box.emit(
            to=target,
            kind="handoff",
            intent="方案已对齐，可以同时开工",
            payload={"artifact": "spec"},
        )


@skill("implement")
def implement(env, pack, box, skill_def) -> None:
    del pack
    release = bool(skill_def.get("release_on_settle"))
    if env["kind"] == "critique":
        done = box.scratch.get("repairs", 0)
        if done >= 1:
            box.fail("修复一轮后仍然失败")
            return
        box.scratch["repairs"] = done + 1
    if release:
        found = box.search("成交释放")
        if not found["ok"] or "成交释放" not in found["data"]["excerpt"]:
            box.fail("修复技能读不到成交释放的知识")
            return
    spec = box.read("spec")
    if not spec["ok"]:
        box.fail(spec["error"])
        return
    source = box.domain.render_ledger(spec["data"], release_on_settle=release, skill_id=skill_def["id"])
    written = box.write_code("src/ledger.py", source, marker=skill_def["id"])
    if not written["ok"]:
        box.fail(written["error"])
        return
    title = "内核修订" if release else "内核初稿"
    published = box.publish(
        "code",
        "code",
        title,
        {"path": "src/ledger.py", "source": source, "release_on_settle": release, "skill": skill_def["id"]},
    )
    if not published["ok"]:
        box.fail(published["error"])
        return
    intent = "按复核与知识库补上成交释放" if release else "提交账本内核初稿，成交释放不在本技能范围内"
    box.emit(
        to="verifier",
        kind="handoff",
        intent=intent,
        payload={"artifact": "code", "repaired": release, "rev": published["data"]["rev"]},
    )


@skill("write_tests")
def write_tests(env, pack, box, skill_def) -> None:
    del env, pack, skill_def
    traced = box.search("追溯矩阵")
    if not traced["ok"] or "追溯矩阵" not in traced["data"]["excerpt"]:
        box.fail("无法读取追溯知识")
        return
    requirements = box.read("prd", "requirements")
    spec = box.read("spec")
    if not requirements["ok"] or not spec["ok"]:
        box.fail("读不到需求或方案")
        return
    try:
        source = box.domain.render_tests(spec["data"], requirements["data"])
    except DomainError as exc:
        box.fail(str(exc))
        return
    written = box.write_code("tests/test_ledger.py", source, marker="write_tests")
    if not written["ok"]:
        box.fail(written["error"])
        return
    box.scratch["tests_written"] = True
    box.scratch["citation"] = traced["data"]["id"]


@skill("run_tests")
def run_tests(env, pack, box, skill_def) -> None:
    del env, pack, skill_def
    code = box.run.store.items.get("code")
    if code is None:
        box.fail("代码还不存在，不能跑测试")
        return
    tested_rev = int(code["rev"])
    result = box.run_tests("tests/test_ledger.py")
    if not result["ok"]:
        box.fail(result["error"])
        return
    box.scratch["last_code_rev"] = tested_rev
    data = result["data"]
    spec = box.run.spec or {}
    box.publish(
        "verification",
        "verification",
        "验收测试结果",
        {
            "passed": data["passed"],
            "failed": data["failed"],
            "exit_code": data["exit_code"],
            "citation": box.scratch.get("citation", ""),
            "tests": [item["test"] for item in spec.get("mappings") or []],
            "code_rev": tested_rev,
        },
    )
    if data["passed"]:
        clarifications = sum(
            1
            for item in box.run.timeline
            if item.get("type") == "message" and item["message"]["kind"] == "clarify"
        )
        box.publish(
            "report",
            "report",
            "港记验收报告",
            {
                "title": "港记验收报告",
                "passed": True,
                "decision_ids": [item["id"] for item in box.run.decisions],
                "clarifications": clarifications,
                "repairs": box.run.scratch.get("implementer", {}).get("repairs", 0),
                "mappings": len(spec.get("mappings") or []),
                "lesson": box.scenario.lesson,
            },
        )
        box.run.status = "accepted"
        box.notice("验收通过")
        return
    summary = "成交之后冷库占用没有下降" if "test_sale_releases_capacity" in data["failed"] else "验收测试未通过"
    box.emit(
        to="implementer",
        kind="critique",
        intent=summary,
        payload={"summary": summary, "failures": data["failed"], "excerpt": data["excerpt"]},
    )
