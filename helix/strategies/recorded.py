"""录制策略：只按场景声明的步骤决定这一拍做什么，不认识角色名。

菜单场与新委托都用它。步骤可以声明 `executor`：`menu` 走菜单执行器，
省略则按角色技能入口执行。`when` 同时查看板与角色记忆。
"""

from __future__ import annotations

from helix.strategies.common import first, go, idle


def decide(agent_id: str, memory: dict, inbox: list[dict], board: dict) -> dict:
    used = set(memory.get("used") or [])
    for step in board.get("record") or []:
        if step.get("agent") != agent_id:
            continue
        if step["id"] in used and not step.get("repeat"):
            continue
        artifact = step.get("artifact")
        if not when(step.get("when") or {}, memory, inbox, board, artifact):
            continue
        message = None
        inbox_kind = (step.get("when") or {}).get("inbox_kind")
        if inbox_kind:
            message = first(inbox, kind=inbox_kind, artifact=artifact)
        action = step.get("action") or step.get("skill")
        skill = step.get("skill") or action
        executor = step.get("executor")
        if executor is None:
            executor = "menu" if board.get("mode") == "menu" else ""
        extra = {"step_id": step["id"], "tools": list(step.get("tools") or [])}
        if executor:
            extra["executor"] = executor
        return go(
            action,
            skill,
            initiative=message is None,
            because=step.get("because") or action,
            message=message,
            extra=extra,
        )
    return idle("没有待执行的录制步骤")


def when(when: dict, memory: dict, inbox: list[dict], board: dict, artifact: str | None = None) -> bool:
    for key, expected in when.items():
        if key == "inbox_kind":
            if first(inbox, kind=expected, artifact=artifact) is None:
                return False
            continue
        if key == "code_changed":
            changed = bool(board.get("code_rev")) and board.get("code_rev") != memory.get("last_code_rev")
            if bool(expected) != changed:
                return False
            continue
        if key == "tests_written":
            if bool(memory.get("tests_written")) != bool(expected):
                return False
            continue
        if key == "has_code":
            if bool(board.get("code_rev")) != bool(expected):
                return False
            continue
        actual = board.get(key)
        if actual is None:
            actual = memory.get(key)
        if isinstance(expected, bool):
            if bool(actual) != expected:
                return False
        elif actual != expected:
            return False
    return True
