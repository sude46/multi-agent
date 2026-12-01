"""澄清技能使用的卷宗规则。它不猜测自然语言，只执行已分类的委托。"""

from __future__ import annotations

import copy


class IntakeError(Exception):
    pass


def _summary(requirements: list[dict]) -> str:
    confirmed = sum(1 for item in requirements if item.get("status") == "confirmed")
    blocked = sum(1 for item in requirements if item.get("status") != "confirmed")
    if blocked:
        return f"已确认 {confirmed} 条，待裁决 {blocked} 条。偏好和没有验收标准的句子没有进入需求。"
    return f"{confirmed} 条需求均已确认。不可逆口径来自委托方答复，不再是默认假设。"


def initial_prd(scenario_data: dict, glossary: str, citations: list[str]) -> dict:
    requirements = []
    for raw in scenario_data["requirements"]:
        item = copy.deepcopy(raw)
        item.setdefault("policy", "")
        requirements.append(item)
    questions = []
    for raw in scenario_data["questions"]:
        item = copy.deepcopy(raw)
        item["resolved"] = False
        questions.append(item)
    notes = scenario_data.get("notes") or []
    return {
        "summary": _summary(requirements),
        "requirements": requirements,
        "open_questions": questions,
        "out_of_scope": [f"{note['text']}（偏好，不进入本迭代）" for note in notes],
        "rejected": copy.deepcopy(scenario_data.get("rejected") or []),
        "glossary": glossary,
        "citations": list(citations),
        "rev_note": "按质量规则分开已确认需求、待裁决问题、偏好和无效句子",
    }


def apply_answers(prd: dict, answers: list[dict]) -> tuple[dict, list[dict]]:
    body = copy.deepcopy(prd)
    requirements = {item["id"]: item for item in body["requirements"]}
    questions = {item["id"]: item for item in body["open_questions"]}
    decisions: list[dict] = []
    for answer in answers:
        qid = answer["question_id"]
        question = questions.get(qid)
        if question is None:
            raise IntakeError(f"卷宗里没有问题 {qid}")
        if question.get("resolved"):
            raise IntakeError(f"{qid} 已经裁决过")
        if question.get("topic") != answer.get("topic"):
            raise IntakeError(f"{qid} 的主题对不上")
        confirms = answer.get("confirms") or {}
        if set(confirms) != set(question.get("blocks") or []):
            raise IntakeError(f"{qid} 确认的需求与阻塞清单不一致")
        for rid, policy in confirms.items():
            req = requirements.get(rid)
            if req is None:
                raise IntakeError(f"没有需求 {rid}")
            if qid not in (req.get("blocks") or []):
                raise IntakeError(f"{rid} 并不被 {qid} 挡住")
            req["status"] = "confirmed"
            req["policy"] = policy
            req["blocks"] = []
        question["resolved"] = True
        question["decision_id"] = answer["decision_id"]
        decisions.append(
            {
                "id": answer["decision_id"],
                "topic": answer["topic"],
                "question_id": qid,
                "choice": answer["choice"],
                "label": answer["label"],
                "rationale": answer["rationale"],
            }
        )
    body["summary"] = _summary(body["requirements"])
    body["rev_note"] = "写入裁决后确认阻塞需求"
    return body, decisions
