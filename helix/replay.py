"""运行回放：把一次运行的信封与节拍存盘，并核对结构是否可复现。"""

from __future__ import annotations

import json
from pathlib import Path


def _messages(engine) -> list[dict]:
    seen: set[str] = set()
    found: list[dict] = []
    for item in engine.timeline:
        message = item.get("message")
        if message and message.get("id") and message["id"] not in seen:
            seen.add(message["id"])
            found.append(message)
    return found


def snapshot(engine) -> dict:
    return {
        "run": engine.id,
        "scenario": engine.scenario.id,
        "status": engine.status,
        "beats": [
            {
                "beat": beat["beat"],
                "trigger": beat.get("trigger"),
                "lanes": [
                    {
                        "agent": lane["agent"],
                        "action": lane["action"],
                        "message_id": lane.get("message_id"),
                        "message_kind": lane.get("message_kind"),
                        "emitted": list(lane.get("emitted") or []),
                    }
                    for lane in beat["lanes"]
                ],
            }
            for beat in engine.beats
        ],
        "messages": [
            {
                "id": message["id"],
                "from": message["from"],
                "to": message["to"],
                "kind": message["kind"],
                "caused_by": message.get("caused_by"),
            }
            for message in _messages(engine)
        ],
        "artifacts": [record["id"] for record in engine.store.index()],
        "decisions": [item["id"] for item in engine.decisions],
    }


def save(engine, path: str | Path) -> dict:
    data = snapshot(engine)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def verify(data: dict) -> dict:
    errors: list[str] = []
    if data.get("status") not in ("accepted", "failed"):
        errors.append("运行没有结论")
    order = {message["id"]: index for index, message in enumerate(data.get("messages") or [])}
    for message in data.get("messages") or []:
        caused_by = message.get("caused_by")
        if not caused_by or not str(caused_by).startswith("m-"):
            continue
        if caused_by not in order:
            errors.append(f"{message['id']} 的因果 {caused_by} 不在回放里")
        elif order[caused_by] > order[message["id"]]:
            errors.append(f"{message['id']} 引用了更晚的信 {caused_by}")
    return {"ok": not errors, "errors": errors}


def fingerprint(data: dict) -> dict:
    """去掉编号后，用于比较两次运行是否走同一条路。"""
    return {
        "status": data.get("status"),
        "lanes": [
            [(lane["agent"], lane["action"]) for lane in beat["lanes"]]
            for beat in data.get("beats") or []
        ],
        "messages": [
            (message["from"], message["to"], message["kind"])
            for message in data.get("messages") or []
        ],
        "artifacts": list(data.get("artifacts") or []),
    }
