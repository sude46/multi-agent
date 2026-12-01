"""决策形状的公共构件。策略只产出 decision，不执行动作。"""

from __future__ import annotations


def idle(because: str) -> dict:
    return {"action": "idle", "skill": "", "because": because, "initiative": False, "message": None, "consume": None}


def go(
    action: str,
    skill: str,
    *,
    initiative: bool = False,
    because: str,
    message: dict | None = None,
    consume: dict | None = None,
    extra: dict | None = None,
) -> dict:
    decision = {
        "action": action,
        "skill": skill,
        "because": because,
        "initiative": initiative,
        "message": message,
        "consume": consume,
    }
    if extra:
        decision.update(extra)
    return decision


def first(inbox: list[dict], *, kind: str, artifact: str | None = None) -> dict | None:
    for message in inbox:
        if message.get("kind") != kind:
            continue
        if artifact and (message.get("payload") or {}).get("artifact") != artifact:
            continue
        return message
    return None


def latest(inbox: list[dict], *, kind: str, artifact: str | None = None) -> dict | None:
    found = None
    for message in inbox:
        if message.get("kind") != kind:
            continue
        if artifact and (message.get("payload") or {}).get("artifact") != artifact:
            continue
        found = message
    return found
