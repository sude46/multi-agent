"""加载港记委托，并核对散文、结构化需求和委托方口径是同一份材料。"""

from __future__ import annotations

import json
from pathlib import Path

from helix.domain import harbor
from helix.intake import IntakeError

ROOT = Path(__file__).resolve().parents[1]


class Scenario:
    def __init__(self, data: dict, brief: str, oracle: dict, domain: object) -> None:
        self.data = data
        self.brief = brief
        self.oracle = oracle
        self.domain = domain
        self.id = data["id"]
        self.name = data["name"]
        self.tagline = data["tagline"]
        self.mission = data["mission"]
        self.capacity_kg = data["capacity_kg"]
        self.lesson = data["lesson"]


def load_scenario(scenario_id: str = "harbor", root: Path | None = None) -> Scenario:
    base = (root or ROOT) / "scenarios" / scenario_id
    data = json.loads((base / "scenario.json").read_text(encoding="utf-8"))
    brief = (base / "brief.md").read_text(encoding="utf-8")
    oracle = json.loads((base / "oracle.json").read_text(encoding="utf-8"))
    domain = {"harbor": harbor}[scenario_id]
    validate_scenario(data, brief, oracle)
    return Scenario(data, brief, oracle, domain)


def validate_scenario(data: dict, brief: str, oracle: dict) -> None:
    requirements = data["requirements"]
    questions = data["questions"]
    by_req = {item["id"]: item for item in requirements}
    by_q = {item["id"]: item for item in questions}
    if len(by_req) != len(requirements) or len(by_q) != len(questions):
        raise IntakeError("需求或问题编号重复")
    for req in requirements:
        anchor = req.get("anchor") or ""
        if anchor not in brief:
            raise IntakeError(f"委托书里找不到 {req['id']} 的原句：{anchor}")
        if not req.get("acceptance"):
            raise IntakeError(f"{req['id']} 没有验收标准")
        if req["status"] == "confirmed":
            if req.get("blocks"):
                raise IntakeError(f"已确认的 {req['id']} 不能再被问题挡住")
        elif req["status"] == "blocked":
            if not req.get("blocks"):
                raise IntakeError(f"{req['id']} 标记为待裁决，却没有问题")
            for qid in req["blocks"]:
                if qid not in by_q or req["id"] not in by_q[qid]["blocks"]:
                    raise IntakeError(f"{req['id']} 与 {qid} 的阻塞关系不一致")
        else:
            raise IntakeError(f"{req['id']} 状态无法识别")
    for question in questions:
        if not question.get("irreversible"):
            raise IntakeError(f"{question['id']} 必须标成不可逆")
        if set(question["blocks"]) != {
            req["id"] for req in requirements if question["id"] in req.get("blocks", [])
        }:
            raise IntakeError(f"{question['id']} 的阻塞清单不完整")
    for note in data.get("notes") or []:
        if note.get("anchor", note["text"]) not in brief:
            raise IntakeError("偏好原句不在委托书里")
        if note.get("class") != "preference":
            raise IntakeError("目前只接受标成偏好的旁注")
    for rejected in data.get("rejected") or []:
        if rejected["text"] not in brief:
            raise IntakeError("无效句子不在委托书里")
        if not rejected.get("reason"):
            raise IntakeError("无效句子要写明原因")
    answers = oracle.get("answers") or {}
    if set(answers) != set(by_q):
        raise IntakeError("委托方口径没有覆盖全部不可逆问题")
    seen: set[str] = set()
    for qid, answer in answers.items():
        if answer.get("topic") != by_q[qid]["topic"]:
            raise IntakeError(f"{qid} 的口径主题不一致")
        if answer["decision_id"] in seen:
            raise IntakeError("裁决编号重复")
        seen.add(answer["decision_id"])
        if set(answer.get("confirms") or {}) != set(by_q[qid]["blocks"]):
            raise IntakeError(f"{qid} 的口径没有正好确认被它挡住的需求")
