"""A2A/1：角色之间只通过信封说话。"""

from __future__ import annotations

A2A_VERSION = "a2a/1"

KIND_LABELS = {
    "task": "派工",
    "handoff": "移交",
    "clarify": "请示",
    "clarify_reply": "答复",
    "critique": "复核",
    "escalate": "升级",
    "notice": "侧记",
}

KINDS = set(KIND_LABELS)


class ProtocolError(Exception):
    pass


def validate_message(msg: dict) -> list[str]:
    errors: list[str] = []
    if msg.get("v") != A2A_VERSION:
        errors.append("协议版本必须是 a2a/1")
    for key in ("id", "run", "from", "to", "kind", "intent"):
        if not msg.get(key):
            errors.append(f"缺少 {key}")
    if msg.get("kind") not in KINDS:
        errors.append("未知的消息类型")
    if not isinstance(msg.get("payload"), dict):
        errors.append("正文必须是对象")
    if not isinstance(msg.get("refs"), list):
        errors.append("引用必须是列表")
    expects = msg.get("expects")
    if expects is not None and not isinstance(expects, dict):
        errors.append("expects 必须是对象或空")
    if not isinstance(msg.get("turn"), int):
        errors.append("回合号必须是整数")
    payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
    kind = msg.get("kind")
    if kind == "task":
        if not isinstance(payload.get("goal"), str) or not payload.get("goal"):
            errors.append("派工必须带 goal")
        if msg.get("to") == msg.get("from") and not payload.get("bootstrap"):
            errors.append("派工不能发给自己")
    if kind == "handoff" and not payload.get("artifact"):
        errors.append("移交必须指向工件")
    if kind == "clarify":
        ids = payload.get("question_ids")
        if not isinstance(ids, list) or not ids:
            errors.append("请示必须带上问题编号")
        if msg.get("to") == msg.get("from"):
            errors.append("不能向自己请示")
    if kind == "clarify_reply":
        ids = payload.get("decision_ids")
        if not isinstance(ids, list) or not ids:
            errors.append("答复必须引用裁决编号")
    if kind == "critique":
        if not payload.get("summary"):
            errors.append("复核必须有摘要")
        failures = payload.get("failures")
        if not isinstance(failures, list) or not failures:
            errors.append("复核必须列出失败项")
    if kind == "escalate" and not payload.get("summary"):
        errors.append("升级必须说明原因")
    if kind == "notice" and msg.get("to") != "*":
        errors.append("侧记广播给时间线")
    if msg.get("to") == "*" and kind != "notice":
        errors.append("只有侧记可以广播")
    if payload.get("initiative") and not msg.get("caused_by"):
        errors.append("主动发信要用决定编号填上因果")
    if msg.get("caused_by") is None and not payload.get("bootstrap"):
        errors.append("缺少因果编号")
    return errors
