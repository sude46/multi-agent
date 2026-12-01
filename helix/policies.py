"""策略选择：三个场景统一走通用录制策略。

内核不认识角色；下一拍做什么，全部来自场景声明的 record/brain 步骤。
"""

from __future__ import annotations

from helix.strategies import recorded


def for_scenario(scenario):
    return recorded


def decide(engine, agent_id: str, memory: dict, inbox: list[dict], board: dict) -> dict:
    policy = getattr(engine, "policy", None)
    if policy is None:
        from helix.strategies.common import idle

        return idle("没有可用策略")
    return policy.decide(agent_id, memory, inbox, board)
