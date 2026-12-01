"""节拍循环：每一拍里，该动的角色各走一步，记同一个节拍号。"""

from __future__ import annotations

import secrets
import shutil
from pathlib import Path

from helix.artifacts import ArtifactStore
from helix.context import Budget, build_pack
from helix.harness import load_harness
from helix.loop import tick_agent
from helix.mailbox import Mailbox
from helix.protocol import A2A_VERSION, KIND_LABELS, ProtocolError, validate_message
from helix.scenario import ROOT, load_scenario
from helix.skillbook import REGISTRY
from helix.toolbox import Box

STAGES = [
    ("elicit", "澄清"),
    ("resolve", "裁决"),
    ("specify", "方案"),
    ("gate", "门禁"),
    ("build", "实现"),
    ("verify", "验证"),
    ("remediate", "修复"),
    ("accept", "验收"),
]

BEAT_ORDER = ["conductor", "analyst", "architect", "verifier", "implementer"]


class Engine:
    def __init__(self, scenario, harness, workdir: Path, run_id: str) -> None:
        self.scenario = scenario
        self.harness = harness
        self.workdir = workdir
        self.id = run_id
        self.store = ArtifactStore()
        self.seq = 0
        self.mailbox = Mailbox(list(harness.agents))
        self.timeline: list[dict] = []
        self.beats: list[dict] = []
        self.decisions: list[dict] = []
        self.requirements: list[dict] = []
        self.questions: list[dict] = []
        self.spec: dict | None = None
        self.adr: dict | None = None
        self.pins: list[dict] = []
        self.scratch: dict[str, dict] = {}
        self.gate_ok = False
        self.conductor_paused = False
        self.beat_no = 0
        self.tick_code_rev = 0
        self.stage = "pending"
        self.stage_log: list[str] = []
        self.status = "ready"
        self.reason = ""
        self.stage_names = [item[0] for item in STAGES]
        self.stage_labels = dict(STAGES)

    @classmethod
    def start(cls, scenario: str = "harbor", workdir: Path | None = None, root: Path | None = None, clean: bool = False) -> "Engine":
        root = root or ROOT
        scenario_obj = load_scenario(scenario, root)
        harness = load_harness(REGISTRY, root)
        run_id = f"{scenario}-{secrets.token_hex(3)}"
        folder = workdir or (root / "workspace" / run_id)
        if clean and folder.exists():
            shutil.rmtree(folder)
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "tests").mkdir(parents=True, exist_ok=True)
        return cls(scenario_obj, harness, folder, run_id if workdir is None else folder.name)

    def next_id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}-{self.seq:03d}"

    def new_message(
        self,
        *,
        frm: str,
        to: str,
        kind: str,
        intent: str,
        payload: dict,
        caused_by: str | None,
        refs: list,
        expects: dict | None,
        bootstrap: bool,
    ) -> dict:
        message = {
            "v": A2A_VERSION,
            "id": self.next_id("m"),
            "run": self.id,
            "turn": self.seq,
            "from": frm,
            "to": to,
            "kind": kind,
            "intent": intent,
            "caused_by": caused_by,
            "refs": refs,
            "expects": expects,
            "payload": payload,
        }
        if bootstrap:
            message["payload"] = {**payload, "bootstrap": True}
        errors = validate_message(message)
        known = set(self.harness.agents) | {"*"}
        if frm not in self.harness.agents:
            errors.append(f"未知发送方 {frm}")
        if to not in known:
            errors.append(f"未知接收方 {to}")
        if errors:
            raise ProtocolError("；".join(errors))
        return message

    def sync_artifact(self, record: dict) -> None:
        if record["id"] == "prd":
            self.requirements = record["body"]["requirements"]
            self.questions = record["body"]["open_questions"]
        elif record["id"] == "spec":
            self.spec = record["body"]
        elif record["id"] == "adr":
            self.adr = record["body"]

    def make_box(self, agent_id: str, skill: dict, pack_spent: int = 0) -> Box:
        if hasattr(skill, "as_dict"):
            skill = skill.as_dict()
        agent = self.harness.agents[agent_id]
        return Box(self, agent, skill, Budget(agent.budget, pack_spent, agent.fetch_cap), current=None)

    def pack_for(self, agent, env: dict) -> dict:
        handled = [item["message"] for item in self.timeline if item.get("type") == "message" and item.get("message")]
        return build_pack(
            budget=agent.budget,
            fetch_cap=agent.fetch_cap,
            mission=self.scenario.mission,
            pins=self.pins,
            decisions=self.decisions,
            requirement_index=[
                {
                    "id": item["id"],
                    "title": item["title"],
                    "status": item["status"],
                    "blocks": list(item.get("blocks") or []),
                }
                for item in self.requirements
            ],
            questions=[
                {
                    "id": item["id"],
                    "topic": item["topic"],
                    "prompt": item["prompt"],
                    "resolved": item.get("resolved", False),
                    "blocks": list(item.get("blocks") or []),
                }
                for item in self.questions
            ],
            artifacts=self.store.index(),
            transcript=handled,
            refs=env.get("refs") or [],
        )

    def beat(self) -> dict:
        if self.status in ("accepted", "failed"):
            return {**self.public_state(), "stepped": False}
        if self.status == "ready":
            self.status = "running"
        self.beat_no += 1
        code = self.store.items.get("code")
        self.tick_code_rev = 0 if code is None else int(code["rev"])
        lanes = []
        handled_id = None
        for agent_id in BEAT_ORDER:
            if agent_id not in self.harness.agents:
                continue
            self.tick_code_rev = 0 if self.store.items.get("code") is None else int(self.store.items["code"]["rev"])
            lane = tick_agent(self, agent_id)
            lanes.append(lane)
            if lane.get("message_id"):
                handled_id = lane["message_id"]
        self.beats.append({"beat": self.beat_no, "lanes": lanes})
        self._project_stage()
        if self.status != "failed" and self.stage == "accept":
            self.status = "accepted"
        return {**self.public_state(), "stepped": True, "handled_id": handled_id, "beat": self.beat_no}

    def step(self) -> dict:
        return self.beat()

    def play(self) -> dict:
        state = self.public_state()
        for _ in range(16):
            if self.status in ("accepted", "failed"):
                break
            state = self.beat()
        else:
            if self.status not in ("accepted", "failed"):
                self.status = "failed"
                self.reason = "超过最大节拍"
                state = {**self.public_state(), "stepped": False}
        return state

    def _project_stage(self) -> None:
        stage = derive_stage(self)
        if stage != self.stage:
            self.stage = stage
            if stage != "pending":
                self.stage_log.append(stage)

    def public_state(self) -> dict:
        return {
            "id": self.id,
            "scenario": {"id": self.scenario.id, "name": self.scenario.name, "tagline": self.scenario.tagline},
            "status": self.status,
            "reason": self.reason,
            "stage": self.stage,
            "stages": [{"id": key, "label": label} for key, label in STAGES],
            "stage_log": list(self.stage_log),
            "queue": [],
            "inboxes": self.mailbox.snapshot(),
            "beats": self.beats,
            "conductor_paused": self.conductor_paused,
            "timeline": self.timeline,
            "decisions": self.decisions,
            "requirements": self.requirements,
            "questions": self.questions,
            "pins": self.pins,
            "scratch": self.scratch,
            "artifacts": [_public_artifact(item) for item in self.store.items.values()],
            "agents": [
                {
                    "id": agent.id,
                    "name": agent.name,
                    "voice": agent.voice,
                    "budget": agent.budget,
                    "fetch_cap": agent.fetch_cap,
                }
                for agent in self.harness.agents.values()
            ],
            "labels": KIND_LABELS,
        }


def derive_stage(run) -> str:
    """界面上的阶段从卷宗推出来，不决定谁在下一拍醒来。"""
    if run.status == "accepted":
        return "accept"
    verification = run.store.items.get("verification")
    if verification and not verification["body"].get("passed"):
        return "remediate"
    if run.scratch.get("implementer", {}).get("repairs") and run.status != "accepted":
        if not (verification and verification["body"].get("passed")):
            return "remediate"
    if run.gate_ok and run.store.items.get("code"):
        if run.scratch.get("verifier", {}).get("last_code_rev"):
            return "verify"
        return "build"
    if run.gate_ok:
        return "build"
    if run.spec is not None:
        return "gate" if not run.gate_ok else "specify"
    if any(not item.get("resolved") for item in run.questions):
        clarified = any(
            item.get("type") == "message" and item["message"]["kind"] == "clarify" for item in run.timeline
        )
        return "resolve" if clarified else "elicit"
    if run.requirements:
        return "specify"
    if run.pins:
        return "elicit"
    return "pending"


def _public_artifact(record: dict) -> dict:
    return {
        "id": record["id"],
        "kind": record["kind"],
        "title": record["title"],
        "rev": record["rev"],
        "body": record["body"],
        "history": record["history"],
        "slice_names": list(record["slices"]),
    }
