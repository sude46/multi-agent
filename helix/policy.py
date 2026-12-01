"""站立目标。这一拍做什么，只看自己的记忆、信箱和卷宗，不看调度员有没有派工。"""

from __future__ import annotations


def next_action(agent_id: str, memory: dict, inbox: list[dict], board: dict) -> dict:
    if agent_id == "conductor":
        if not memory.get("pinned") and not board.get("pinned"):
            return _go("pin", "conduct", initiative=True, because="钉上委托书、使命和纪律")
        return _idle("使命已经钉上，不再派工")

    if agent_id == "analyst":
        letter = _first(inbox, kind="clarify")
        if letter:
            return _go("answer", "answer", message=letter, because="信箱里有请示")
        if not board.get("has_prd"):
            return _go("elicit", "elicit", initiative=True, because="还没有需求卷宗")
        return _idle("卷宗已在，没有新的请示")

    if agent_id == "architect":
        critique = _first(inbox, kind="critique")
        if critique and not memory.get("spec_rebuilt"):
            return _go("revise", "revise", message=critique, because="门禁退回，修订一次")
        if board.get("blocked") and not memory.get("clarified"):
            return _go(
                "clarify",
                "specify",
                initiative=True,
                message=_first(inbox, kind="handoff", artifact="prd"),
                because="还有不可逆问题没裁决",
            )
        if board.get("blocked") and memory.get("clarified"):
            return _go("clarify", "specify", initiative=True, because="请示过一次仍未裁决")
        reply = _first(inbox, kind="clarify_reply")
        if not board.get("has_prd"):
            return _idle("需求卷宗还没到")
        if not board.get("has_spec"):
            return _go(
                "specify",
                "after_decision",
                message=reply,
                initiative=reply is None,
                because="裁决已经齐，可以写方案",
            )
        if board.get("has_spec") and not board.get("gate_ok"):
            if memory.get("spec_rebuilt"):
                return _go("revise", "revise", initiative=True, because="门禁第二次仍未通过")
            return _go("revise", "revise", initiative=True, because="方案还没通过自己的门禁")
        return _idle("方案已经对齐")

    if agent_id == "verifier":
        if not board.get("gate_ok"):
            return _idle("方案还没对齐")
        if not memory.get("tests_written"):
            return _go(
                "write_tests",
                "write_tests",
                initiative=True,
                message=_first(inbox, kind="handoff", artifact="spec"),
                because="按方案写测试，先不看代码",
            )
        if board.get("code_rev") and board["code_rev"] != memory.get("last_code_rev"):
            return _go(
                "run_tests",
                "run_tests",
                message=_latest(inbox, kind="handoff", artifact="code"),
                initiative=False,
                because="代码版本变了，跑测试",
            )
        return _idle("测试已经跟上当前代码")

    if agent_id == "implementer":
        critique = _first(inbox, kind="critique")
        if critique:
            return _go("repair", "repair", message=critique, because="复核只回到开发")
        if board.get("gate_ok") and not board.get("code_rev"):
            return _go(
                "draft",
                "draft",
                initiative=True,
                message=_first(inbox, kind="handoff", artifact="spec"),
                because="门禁已通过，写初稿",
            )
        if not board.get("gate_ok"):
            return _idle("方案还没对齐")
        return _idle("没有新的复核")

    return _idle("没有这个角色的目标")


def _idle(because: str) -> dict:
    return {"action": "idle", "skill": "", "because": because, "initiative": False, "message": None, "consume": None}


def _go(
    action: str,
    skill: str,
    *,
    initiative: bool = False,
    because: str,
    message: dict | None = None,
    consume: dict | None = None,
) -> dict:
    return {
        "action": action,
        "skill": skill,
        "because": because,
        "initiative": initiative,
        "message": message,
        "consume": consume,
    }


def _first(inbox: list[dict], *, kind: str, artifact: str | None = None) -> dict | None:
    for message in inbox:
        if message.get("kind") != kind:
            continue
        if artifact and (message.get("payload") or {}).get("artifact") != artifact:
            continue
        return message
    return None


def _latest(inbox: list[dict], *, kind: str, artifact: str | None = None) -> dict | None:
    found = None
    for message in inbox:
        if message.get("kind") != kind:
            continue
        if artifact and (message.get("payload") or {}).get("artifact") != artifact:
            continue
        found = message
    return found
