"""一个角色的一拍。有信就处理，没有信也可以按目标行动，空转会留下记录。"""

from __future__ import annotations

from helix.context import Budget, build_pack
from helix.policy import next_action
from helix.protocol import ProtocolError
from helix.skillbook import REGISTRY
from helix.toolbox import Box


def tick_agent(engine, agent_id: str) -> dict:
    if engine.conductor_paused and agent_id == "conductor":
        return _finish(engine, agent_id, "idle", "", "调度员已暂停", None, [], [])
    if engine.status == "failed":
        return _finish(engine, agent_id, "idle", "", "这场已经中断", None, [], [])

    agent = engine.harness.agents[agent_id]
    memory = _memory(engine, agent_id)
    inbox = list(engine.mailbox.boxes[agent_id])
    board = _board(engine)
    decision = next_action(agent_id, memory, inbox, board)
    if decision["action"] == "idle":
        return _finish(engine, agent_id, "idle", "", decision["because"], None, [], [])

    message = decision["message"]
    extra = decision["consume"]
    if message is not None:
        message = engine.mailbox.take(agent_id, message["id"])
    if extra is not None and (message is None or extra["id"] != message["id"]):
        engine.mailbox.take(agent_id, extra["id"])

    skill = _skill(agent, decision["skill"])
    decision_id = engine.next_id(f"dec-{agent_id}")
    env = message if message is not None else _initiative_env(engine, agent_id, decision_id, decision["action"])
    pack = engine.pack_for(agent, env if message is not None else {"refs": []})
    box = Box(
        engine,
        agent,
        skill.as_dict(),
        Budget(agent.budget, pack["spent"], agent.fetch_cap),
        message,
        decision_id=decision_id,
        force_initiative=bool(decision["initiative"] or message is None),
    )
    try:
        REGISTRY[skill.entry](env, pack, box, skill.as_dict())
    except ProtocolError as exc:
        engine.status = "failed"
        engine.reason = str(exc)
        box.trace.append({"tool": "protocol", "ok": False, "summary": {"error": str(exc)}, "cost": 0})
    for outgoing in box.outgoing:
        engine.mailbox.deliver(outgoing)
    for notice in box.notices:
        engine.timeline.append({"type": "notice", "message": notice, "beat": engine.beat_no})
    emitted = [item["id"] for item in box.outgoing]
    focus = message["id"] if message is not None else engine.next_id("act")
    engine.timeline.append(
        {
            "type": "message" if message is not None else "action",
            "id": focus,
            "beat": engine.beat_no,
            "agent": agent_id,
            "action": decision["action"],
            "message": message,
            "skill": skill.id,
            "pack": pack,
            "trace": box.trace,
            "emitted": emitted,
        }
    )
    lane = _finish(engine, agent_id, decision["action"], skill.id, decision["because"], message, box.trace, emitted)
    lane["focus"] = focus
    return lane


def _finish(engine, agent_id: str, action: str, skill: str, because: str, message, trace, emitted) -> dict:
    kinds = []
    if emitted:
        delivered = {item["id"]: item for box in engine.mailbox.boxes.values() for item in box}
        # 刚发出的信还在收件箱里；升级失败时可能没有投出。
        for item_id in emitted:
            found = delivered.get(item_id)
            if found:
                kinds.append(found["kind"])
    code = engine.store.items.get("code")
    code_rev = 0 if code is None else int(code["rev"])
    # code_rev_before 在动作之前量。写测试排在写代码前，所以这里若动作是 write_tests，版本仍是动作前的。
    # 开发在同一拍的后面才发布代码。记录用动作前快照，由 beat() 传入更准确。
    lane = {
        "agent": agent_id,
        "action": action,
        "skill": skill,
        "because": because,
        "message_id": None if message is None else message["id"],
        "trace": trace,
        "emitted": emitted,
        "emitted_kinds": kinds,
        "code_rev_before": engine.tick_code_rev,
    }
    if action == "idle":
        engine.timeline.append(
            {"type": "idle", "beat": engine.beat_no, "agent": agent_id, "because": because}
        )
    return lane


def _memory(engine, agent_id: str) -> dict:
    data = engine.scratch.get(agent_id, {})
    return {
        "pinned": bool(data.get("pinned")),
        "clarified": bool(data.get("clarified")),
        "spec_rebuilt": bool(data.get("spec_rebuilt")),
        "repairs": int(data.get("repairs") or 0),
        "tests_written": bool(data.get("tests_written")),
        "last_code_rev": int(data.get("last_code_rev") or 0),
    }


def _board(engine) -> dict:
    code = engine.store.items.get("code")
    return {
        "pinned": any(item["key"] == "mission" for item in engine.pins),
        "has_prd": "prd" in engine.store.items,
        "blocked": any(item.get("status") != "confirmed" for item in engine.requirements),
        "has_spec": engine.spec is not None,
        "gate_ok": bool(engine.gate_ok),
        "code_rev": 0 if code is None else int(code["rev"]),
    }


def _skill(agent, skill_id: str):
    for skill in agent.skills:
        if skill.id == skill_id:
            return skill
    raise KeyError(f"{agent.id} 没有技能 {skill_id}")


def _initiative_env(engine, agent_id: str, decision_id: str, action: str) -> dict:
    return {
        "id": decision_id,
        "run": engine.id,
        "from": agent_id,
        "to": agent_id,
        "kind": "task",
        "intent": action,
        "caused_by": decision_id,
        "refs": [],
        "expects": None,
        "payload": {"goal": action, "initiative": True},
    }
