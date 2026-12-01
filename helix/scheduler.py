"""一拍由谁醒来。顺序来自参与者声明，派发来自策略与信箱。

内核不认识角色名：上场顺序由 AGENT.md 的 order 决定，谁有活由场景策略判定。
"""

from __future__ import annotations


def order(engine) -> list[str]:
    """看板上的上场顺序，来自参与者声明而不是内核常量。"""
    return engine.participants.ordered()


def dispatch(engine) -> list[str]:
    """这一拍真正要 tick 的角色：有活、且没有被一份未裁决的冲突停手。

    被人工暂停的角色仍要 tick 一拍，用来在看板上留下「已暂停」的记录。
    """
    from helix import arbiter

    suspended = {party for item in arbiter.open_items(engine) for party in item.get("parties") or []}
    paused = set(getattr(engine, "paused_agents", set()) or set())
    live = engine.scenario.mode == "live"
    awake: list[str] = []
    for agent_id in order(engine):
        if agent_id in paused:
            awake.append(agent_id)
            continue
        if agent_id in suspended:
            continue
        if live or _decide(engine, agent_id).get("action") != "idle":
            awake.append(agent_id)
    return awake


def _decide(engine, agent_id: str) -> dict:
    """只看不改：用策略的同一个入口判断这个角色这一拍有没有活。"""
    from helix import policies
    from helix.loop import _board, _memory

    memory = _memory(engine, agent_id)
    inbox = list(engine.mailbox.boxes[agent_id])
    board = _board(engine)
    return policies.decide(engine, agent_id, memory, inbox, board)


def idle_lane(engine, agent_id: str, because: str = "") -> dict:
    """没被派发的角色也要留一条空转记录，看板不能缺位。"""
    return {
        "agent": agent_id,
        "action": "idle",
        "skill": "",
        "because": because or "这一拍没有轮到它",
        "message_id": None,
        "trace": [],
        "emitted": [],
        "emitted_kinds": [],
        "code_rev_before": engine.tick_code_rev,
        "trigger": None,
    }
