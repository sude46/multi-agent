"""装载场景，并核对散文、结构化需求和委托方口径是同一份材料。

内核不 import 任何场景业务；港记的领域模型与代码模板放在 `scenarios/harbor/domain.py`，
装载时按路径加载。别的场景要在目录里放自己的 domain.py。
"""

from __future__ import annotations

import json
import sys
from importlib import util as importlib_util
from pathlib import Path

from helix.intake import IntakeError

ROOT = Path(__file__).resolve().parents[1]


class ScenarioError(Exception):
    """场景插件报出的业务错误。内核只负责把它转成失败，不认识具体业务。"""


def load_domain(base: Path):
    """按路径加载场景自带的 domain.py；同一个场景只执行一次。"""
    path = base / "domain.py"
    if not path.exists():
        return None
    name = f"helix_scenario_{base.name}_domain"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib_util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise IntakeError(f"{path} 无法加载")
    module = importlib_util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


COLLABORATION_DEFAULT = {
    "level": "legacy",
    "challenge_quota": {},
    "critique_round_limit": 2,
    "dispute": {"enabled": False, "arbiter": "human", "rule_fallback": "conductor", "max_attempts": 2},
}


class Scenario:
    def __init__(self, data: dict, brief: str, oracle: dict, domain: object, base: Path, brain_steps: list) -> None:
        self.data = data
        self.brief = brief
        self.oracle = oracle
        self.domain = domain
        self.base = base
        self.id = data["id"]
        self.name = data["name"]
        self.tagline = data["tagline"]
        self.mission = data["mission"]
        self.capacity_kg = data.get("capacity_kg")
        self.lesson = data["lesson"]
        self.mode = data.get("mode") or "harbor"
        self.brain_steps = brain_steps
        self._record = data.get("record") or brain_steps or []
        self.collaboration = data.get("collaboration") or COLLABORATION_DEFAULT
        self.recorded = base / "recorded"
        self.max_beats = int(data.get("max_beats") or 16)
        self.agents = list(data["agents"]) if data.get("agents") else None
        self.gate = dict(data["gate"]) if data.get("gate") else None

    @property
    def record(self) -> list[dict]:
        """菜单场的步骤就是 brain_steps，其它场景用数据里声明的 record。"""
        if self.mode == "menu":
            return self.brain_steps
        return self._record


def live_scenario(brief: str) -> Scenario:
    """一场还没录过的委托。没有口径、没有预录步骤，下一拍交给模型。"""
    data = {
        "id": "live",
        "name": "新委托",
        "tagline": "模型选择下一拍",
        "mission": "按这段委托做完。不可逆口径没有裁决之前，不要在方案或代码里假设。这里没有预录口径，要问人就发请示。",
        "lesson": "新委托由模型选动作。港记和分账仍走各自的回归。",
        "mode": "live",
        "max_beats": 24,
        "agents": ["conductor", "analyst", "architect", "verifier", "implementer"],
        "record": [
            {
                "id": "conductor-pin",
                "agent": "conductor",
                "action": "pin",
                "skill": "conduct",
                "when": {"pinned": False},
                "tools": ["artifact.publish", "context.pin"],
            }
        ],
    }
    return Scenario(data, brief.strip(), {"answers": {}}, None, ROOT / "scenarios", [])


def load_scenario(scenario_id: str = "harbor", root: Path | None = None) -> Scenario:
    base = (root or ROOT) / "scenarios" / scenario_id
    data = json.loads((base / "scenario.json").read_text(encoding="utf-8"))
    brief = (base / "brief.md").read_text(encoding="utf-8")
    oracle = json.loads((base / "oracle.json").read_text(encoding="utf-8"))
    mode = data.get("mode") or "harbor"
    if mode == "harbor":
        domain = load_domain(base)
        if domain is None:
            raise IntakeError(f"场景 {scenario_id} 缺少 domain.py")
        validate_scenario(data, brief, oracle)
        record_path = base / "record.json"
        steps = json.loads(record_path.read_text(encoding="utf-8"))["steps"] if record_path.exists() else []
    elif mode == "menu":
        domain = None
        steps = json.loads((base / "brain.json").read_text(encoding="utf-8"))["steps"]
        validate_menu(data, brief, oracle, steps)
    else:
        raise IntakeError(f"无法识别的场景模式 {mode}")
    return Scenario(data, brief, oracle, domain, base, steps)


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


def validate_menu(data: dict, brief: str, oracle: dict, steps: list) -> None:
    actions = [step["action"] for step in steps]
    required = {"publish_prd", "answer", "clarify", "specify", "write_tests", "delegate", "run_tests"}
    missing = required - set(actions)
    if missing:
        raise IntakeError("菜单场缺少动作：" + "、".join(sorted(missing)))
    if sum(1 for action in actions if action == "delegate") < 2:
        raise IntakeError("菜单场要分别录下初稿和修复两次委托")
    prd = next(step["prd"] for step in steps if step["action"] == "publish_prd")
    questions = {item["id"]: item for item in prd["open_questions"]}
    requirements = {item["id"]: item for item in prd["requirements"]}
    if set(oracle.get("answers") or {}) != set(questions):
        raise IntakeError("委托方口径没有覆盖菜单场里的未决问题")
    for req in prd["requirements"]:
        if req.get("anchor", "") not in brief:
            raise IntakeError(f"委托书里找不到 {req['id']} 的原句")
    for qid, answer in oracle["answers"].items():
        if set(answer.get("confirms") or {}) != set(questions[qid].get("blocks") or []):
            raise IntakeError(f"{qid} 的口径没有正好确认被它挡住的需求")
    spec = next(step["spec"] for step in steps if step["action"] == "specify")
    if set(spec.get("policies") or {}) != {item["topic"] for item in oracle["answers"].values()}:
        raise IntakeError("方案策略没有覆盖委托方口径的主题")
    if set(requirements) != {item["req"] for item in spec.get("mappings") or []}:
        raise IntakeError("方案映射没有覆盖菜单场的需求")
