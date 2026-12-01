"""上下文包：裁决永不丢，大切片不自动塞进回合。"""

from __future__ import annotations

import re

AUTO_SLICE_MAX = 280


def text_marks(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    words = re.findall(r"[A-Za-z0-9_]+", text)
    return cjk + len(words)


def marks(obj: object) -> int:
    if obj is None:
        return 0
    if isinstance(obj, str):
        return text_marks(obj)
    if isinstance(obj, bool):
        return 1
    if isinstance(obj, (int, float)):
        return 1
    if isinstance(obj, dict):
        return sum(text_marks(str(key)) + marks(value) for key, value in obj.items())
    if isinstance(obj, (list, tuple)):
        return sum(marks(item) for item in obj)
    return text_marks(str(obj))


class Budget:
    def __init__(self, limit: int, spent: int, fetch_cap: int) -> None:
        self.limit = limit
        self.spent = spent
        self.fetch_cap = fetch_cap

    @property
    def remaining(self) -> int:
        return self.limit - self.spent

    def try_read(self, cost: int) -> tuple[bool, str]:
        if cost > self.fetch_cap:
            return False, "超过单次读取上限"
        if cost > self.remaining:
            return False, "超过本回合剩余额度"
        self.spent += cost
        return True, ""


def _relevance(art_id: str, slice_name: str, refs: list[dict]) -> int:
    for ref in refs:
        if ref.get("artifact") == art_id and ref.get("slice") in (None, "", slice_name):
            return 100
    if slice_name == "glossary":
        return 40
    if slice_name == "requirements":
        return 80
    if slice_name in {"summary", "out_of_scope", "rejected"}:
        return 70
    if slice_name in {"source", "full"}:
        return 8
    if slice_name in {"policies", "mappings", "invariants"}:
        return 30
    return 24


def build_pack(
    *,
    budget: int,
    fetch_cap: int,
    mission: str,
    pins: list[dict],
    decisions: list[dict],
    requirement_index: list[dict],
    questions: list[dict],
    artifacts: list[dict],
    transcript: list[dict],
    refs: list[dict] | None = None,
    auto_max: int = AUTO_SLICE_MAX,
) -> dict:
    """组装一个角色本回合看得见的上下文。

    使命、纪律、裁决和需求索引始终完整保留。
    超过 auto_max 刻度的切片只留在目录里，必须用工具读取。
    """
    refs = refs or []
    must_marks = (
        marks(mission)
        + marks(pins)
        + marks(decisions)
        + marks(requirement_index)
        + marks(questions)
    )
    room = budget - fetch_cap - must_marks
    if room < 0:
        room = 0
    forced = must_marks > budget

    candidates: list[dict] = []
    for art in artifacts:
        for slice_name, value in (art.get("slices") or {}).items():
            cost = marks(value)
            score = _relevance(art["id"], slice_name, refs)
            candidates.append(
                {
                    "name": f"{art['id']}·{slice_name}",
                    "marks": cost,
                    "score": score,
                    "text": value if isinstance(value, str) else None,
                    "preview": value,
                }
            )
    candidates.sort(key=lambda item: (-item["score"], item["marks"], item["name"]))

    sections: list[dict] = []
    used = 0
    for item in candidates:
        if item["score"] < 10:
            sections.append({**_public_section(item), "included": False, "reason": "与本回合关系太弱"})
            continue
        if item["marks"] > auto_max:
            sections.append(
                {
                    **_public_section(item),
                    "included": False,
                    "reason": "超过自动装入上限，需用工具按切片读取",
                }
            )
            continue
        if item["marks"] > room - used:
            sections.append(
                {
                    **_public_section(item),
                    "included": False,
                    "reason": "装入后会挤占预留给工具的额度",
                }
            )
            continue
        used += item["marks"]
        body = item["text"] if item["text"] is not None else item["preview"]
        sections.append({**_public_section(item), "included": True, "text": body, "reason": ""})

    recent_src = transcript[-4:]
    older = transcript[:-4] if len(transcript) > 4 else []
    recent = [
        {
            "id": msg["id"],
            "kind": msg["kind"],
            "from": msg["from"],
            "to": msg["to"],
            "intent": msg["intent"],
        }
        for msg in recent_src
    ]
    digest = "\n".join(
        f"{msg['id']} {msg['kind']} {msg['from']}→{msg['to']} {msg['intent']}" for msg in older
    )
    # 近期索引和压缩摘要是目录，不占用预留给工具读取的额度。
    spent = must_marks + used
    return {
        "budget": budget,
        "fetch_cap": fetch_cap,
        "spent": spent,
        "remaining": budget - spent,
        "forced_overrun": forced or spent > budget,
        "mission": mission,
        "pins": pins,
        "decisions": decisions,
        "requirement_index": requirement_index,
        "questions": questions,
        "sections": sections,
        "recent": recent,
        "digest": digest,
    }


def _public_section(item: dict) -> dict:
    return {"name": item["name"], "marks": item["marks"], "score": item["score"]}
