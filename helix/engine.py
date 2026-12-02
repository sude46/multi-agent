"""节拍循环：每一拍里，该动的角色各走一步，记同一个节拍号。"""

from __future__ import annotations

import copy
import json
import os
import secrets
import shlex
import shutil
from datetime import datetime, timezone
from pathlib import Path

from helix import arbiter, persistence, policies
from helix.artifacts import ArtifactStore
from helix.bus import MessageBus
from helix.coder import ExternalCoder, ScriptedCoder
from helix.context import Budget, build_pack
from helix.harness import load_harness
from helix.loop import tick_agent
from helix.model_client import OpenAIClient
from helix.participants import Participants
from helix.protocol import A2A_VERSION, KIND_LABELS, ProtocolError, validate_message
from helix.scenario import ROOT, live_scenario, load_scenario
from helix.scheduler import dispatch, idle_lane, order
from helix.skillbook import REGISTRY
from helix.task import load_tasks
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

_UNSET = object()


def _coder_from_env():
    raw = (os.environ.get("HELIX_CODER_COMMAND") or "").strip()
    if not raw:
        return None
    return ExternalCoder(shlex.split(raw, posix=os.name != "nt"))


class Engine:
    def __init__(self, scenario, harness, workdir: Path, run_id: str, coder=None) -> None:
        self.scenario = scenario
        self.harness = harness
        self.workdir = workdir
        self.id = run_id
        self.owner = "local"
        self.root = ROOT
        self.store = ArtifactStore()
        self.seq = 0
        self.participants = Participants(harness)
        self.bus = MessageBus(list(harness.agents))
        self.mailbox = self.bus
        self.policy = policies.for_scenario(scenario)
        self.tasks = load_tasks(scenario)
        self.paused_agents: set[str] = set()
        self.timeline: list[dict] = []
        self.beats: list[dict] = []
        self.decisions: list[dict] = []
        self.sent_kinds: dict[str, int] = {}
        self.requirements: list[dict] = []
        self.questions: list[dict] = []
        self.answered_decisions: set[str] = set()
        self.spec: dict | None = None
        self.adr: dict | None = None
        self.pins: list[dict] = []
        self.scratch: dict[str, dict] = {}
        self.gate_ok = False
        self.beat_no = 0
        self.tick_code_rev = 0
        self.stage = "pending"
        self.stage_log: list[str] = []
        self.status = "ready"
        self.reason = ""
        self.stage_names = [item[0] for item in STAGES]
        self.stage_labels = dict(STAGES)
        self.coder = coder
        self.model = None
        self.relaxed = False
        self.faults: dict = {}
        self._beat: dict | None = None

    @classmethod
    def start(cls, scenario: str = "harbor", workdir: Path | None = None, root: Path | None = None, clean: bool = False, coder=None, owner: str = "local") -> "Engine":
        root = root or ROOT
        scenario_obj = load_scenario(scenario, root)
        harness = load_harness(REGISTRY, root, scenario_obj.agents)
        run_id = f"{scenario}-{secrets.token_hex(3)}"
        folder = (workdir or (root / "workspace" / run_id)).resolve()
        if clean and folder.exists():
            shutil.rmtree(folder)
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "tests").mkdir(parents=True, exist_ok=True)
        if coder is None and scenario_obj.mode == "menu":
            coder = ScriptedCoder(scenario_obj.recorded)
        engine = cls(scenario_obj, harness, folder, run_id if workdir is None else folder.name, coder)
        engine.owner = owner
        engine.root = root
        engine.save()
        return engine

    @classmethod
    def start_live(
        cls,
        brief: str,
        workdir: Path | None = None,
        root: Path | None = None,
        model=None,
        coder=_UNSET,
        faults: dict | None = None,
        relaxed: bool = False,
        owner: str = "local",
    ) -> "Engine":
        text = brief.strip()
        if not text:
            raise ValueError("委托是空的")
        root = root or ROOT
        scenario_obj = live_scenario(text)
        harness = load_harness(REGISTRY, root, scenario_obj.agents)
        run_id = f"live-{secrets.token_hex(3)}"
        folder = (workdir or (root / "workspace" / run_id)).resolve()
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "tests").mkdir(parents=True, exist_ok=True)
        if coder is _UNSET:
            coder = _coder_from_env()
        if model is None:
            model = OpenAIClient.from_env()
        engine = cls(scenario_obj, harness, folder, run_id if workdir is None else folder.name, coder)
        engine.owner = owner
        engine.root = root
        engine.model = model
        engine.faults = dict(faults or {})
        engine.relaxed = bool(relaxed)
        engine.save()
        return engine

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
        if kind == "clarify_reply":
            settled = {item["id"] for item in self.decisions}
            unknown = [item for item in (payload.get("decision_ids") or []) if item not in settled]
            if unknown:
                errors.append("答复引用了不存在的裁决：" + "、".join(str(item) for item in unknown))
        if errors:
            raise ProtocolError("；".join(errors))
        self.sent_kinds[message["kind"]] = self.sent_kinds.get(message["kind"], 0) + 1
        if kind == "clarify_reply":
            self.answered_decisions.update(payload.get("decision_ids") or [])
        return message

    def check_ownership(self, agent_id: str, art_id: str) -> None:
        """工件只能由声明了这项产出的角色发布；没有声明产出的工件不限制。"""
        if getattr(self, "relaxed", False):
            return
        producers = set(self.participants.producers_of(art_id))
        if producers and agent_id not in producers:
            raise ProtocolError(f"{agent_id} 不产出 {art_id}")

    def check_artifact(self, art_id: str, body: object) -> None:
        """工件进卷宗前先校验形状；模型交回的结构不对就把这一拍退回去。"""
        if art_id == "prd":
            if not isinstance(body, dict):
                raise ProtocolError("需求卷宗必须是对象")
            requirements = body.get("requirements")
            questions = body.get("open_questions") or []
            if not isinstance(requirements, list) or not all(isinstance(item, dict) for item in requirements):
                raise ProtocolError("需求卷宗的 requirements 必须是对象列表")
            if not isinstance(questions, list) or not all(isinstance(item, dict) for item in questions):
                raise ProtocolError("需求卷宗的 open_questions 必须是对象列表")
            if any(not item.get("id") for item in requirements):
                raise ProtocolError("每条需求都要有 id")
        elif art_id == "spec":
            if (
                not isinstance(body, dict)
                or not isinstance(body.get("policies"), dict)
                or not isinstance(body.get("mappings"), list)
            ):
                raise ProtocolError("方案要带 policies 对象和 mappings 列表")
        elif art_id == "adr":
            if not isinstance(body, dict):
                raise ProtocolError("ADR 必须是对象")
            for key in ("title", "citation", "rejected"):
                if key not in body:
                    raise ProtocolError(f"ADR 缺少 {key}")

    def sync_artifact(self, record: dict) -> None:
        self.check_artifact(record["id"], record.get("body"))
        if record["id"] == "prd" and isinstance(record.get("body"), dict):
            # 模型交回的需求字段可能不全：缺标题用编号，缺状态按已确认处理。
            requirements = []
            for item in record["body"].get("requirements") or []:
                copied = dict(item)
                copied["title"] = copied.get("title") or copied.get("id") or ""
                copied["status"] = copied.get("status") or "confirmed"
                copied["blocks"] = list(copied.get("blocks") or [])
                requirements.append(copied)
            questions = []
            for item in record["body"].get("open_questions") or []:
                copied = dict(item)
                copied["topic"] = copied.get("topic") or "policy"
                copied["prompt"] = copied.get("prompt") or copied.get("id") or ""
                copied["blocks"] = list(copied.get("blocks") or [])
                questions.append(copied)
            self.requirements = requirements
            self.questions = questions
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

    @property
    def conductor_paused(self) -> bool:
        """暂停由声明了 pause_target 的参与者决定，内核不写死调度员。"""
        return bool(self.participants.pause_targets() & self.paused_agents)

    @conductor_paused.setter
    def conductor_paused(self, value: bool) -> None:
        for agent_id in self.participants.pause_targets():
            if value:
                self.paused_agents.add(agent_id)
            else:
                self.paused_agents.discard(agent_id)

    def pause(self, agent_id: str, paused: bool = True) -> None:
        """暂停任意在场参与者；调度台与接口都走这里。"""
        if agent_id not in self.harness.agents:
            raise KeyError(agent_id)
        if paused:
            self.paused_agents.add(agent_id)
        else:
            self.paused_agents.discard(agent_id)

    def begin_beat(self) -> dict:
        """开一拍：定节拍号、量代码版本、算出谁该醒。剩下的交给逐角色推进。"""
        if self.status in ("accepted", "failed"):
            return {"stepped": False, "status": self.status, "beat": self.beat_no}
        if self.status == "ready":
            self.status = "running"
        self.beat_no += 1
        code = self.store.items.get("code")
        self.tick_code_rev = 0 if code is None else int(code["rev"])
        # 代码版本在拍首量一次：同一拍里先写测试还是先写代码，只影响展示顺序。
        self._beat = {
            "lanes": [],
            "handled_id": None,
            "trigger": None,
            "awaken": set(dispatch(self)),
        }
        return {"stepped": True, "status": self.status, "beat": self.beat_no}

    def tick_in_beat(self, agent_id: str) -> dict:
        """在当前这一拍里推进一个角色，按开拍时算好的名单决定 tick 还是空转。"""
        ctx = self._beat
        if ctx is None:
            raise RuntimeError("没有开拍就推进角色")
        lane = tick_agent(self, agent_id) if agent_id in ctx["awaken"] else idle_lane(self, agent_id)
        ctx["lanes"].append(lane)
        if lane.get("message_id"):
            ctx["handled_id"] = lane["message_id"]
            ctx["trigger"] = {
                "agent": agent_id,
                "message_id": lane["message_id"],
                "kind": lane.get("message_kind") or "",
            }
        return lane

    def end_beat(self) -> dict:
        """收一拍：落看板、推阶段，必要时直接判验收。"""
        ctx = self._beat
        if ctx is None:
            raise RuntimeError("没有开拍就收拍")
        self._beat = None
        self.beats.append({"beat": self.beat_no, "trigger": ctx["trigger"], "lanes": ctx["lanes"]})
        self._project_stage()
        if self.status != "failed" and self.stage == "accept":
            self.status = "accepted"
        state = {
            **self.public_state(),
            "stepped": True,
            "handled_id": ctx["handled_id"],
            "beat": self.beat_no,
        }
        self.save(state)
        return state

    def beat(self) -> dict:
        if not self.begin_beat()["stepped"]:
            return {**self.public_state(), "stepped": False}
        for agent_id in order(self):
            if agent_id not in self.harness.agents:
                continue
            self.tick_in_beat(agent_id)
        return self.end_beat()

    def step(self) -> dict:
        return self.beat()

    def play(self) -> dict:
        state = self.public_state()
        for _ in range(self.scenario.max_beats):
            if self.status in ("accepted", "failed"):
                break
            state = self.beat()
        else:
            if self.status not in ("accepted", "failed"):
                self.status = "failed"
                self.reason = "超过最大节拍"
                state = {**self.public_state(), "stepped": False}
                self.save(state)
        return state

    def _project_stage(self) -> None:
        stage = derive_stage(self)
        if stage != self.stage:
            self.stage = stage
            if stage != "pending":
                self.stage_log.append(stage)

    def save(self, state: dict | None = None) -> None:
        """公开状态写 run.json 供人看；同一份快照写 run.db 供续跑。"""
        target = self.workdir / "run.json"
        payload = {
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "state": state if state is not None else self.public_state(),
        }
        tmp = target.with_name("run.json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        persistence.save_run(self, payload["state"])

    def snapshot(self) -> dict:
        """续跑所需的全部状态；只在一拍收尾或开场时取，不含半拍。"""
        coder = None
        if self.coder is not None:
            coder = {
                "name": str(getattr(self.coder, "name", "")),
                "command": [str(item) for item in (getattr(self.coder, "command", []) or [])],
            }
        return {
            "v": 1,
            "id": self.id,
            "owner": self.owner,
            "root": str(self.root),
            "scenario": {
                "id": self.scenario.id,
                "mode": self.scenario.mode,
                "brief": self.scenario.brief,
                "max_beats": int(self.scenario.max_beats),
            },
            "workdir": str(self.workdir),
            "status": self.status,
            "reason": self.reason,
            "stage": self.stage,
            "stage_log": copy.deepcopy(self.stage_log),
            "beat_no": self.beat_no,
            "tick_code_rev": self.tick_code_rev,
            "seq": self.seq,
            "gate_ok": self.gate_ok,
            "relaxed": self.relaxed,
            "faults": copy.deepcopy(self.faults),
            "paused_agents": sorted(self.paused_agents),
            "sent_kinds": dict(self.sent_kinds),
            "answered_decisions": sorted(self.answered_decisions),
            "requirements": copy.deepcopy(self.requirements),
            "questions": copy.deepcopy(self.questions),
            "spec": copy.deepcopy(self.spec),
            "adr": copy.deepcopy(self.adr),
            "pins": copy.deepcopy(self.pins),
            "scratch": copy.deepcopy(self.scratch),
            "timeline": copy.deepcopy(self.timeline),
            "beats": copy.deepcopy(self.beats),
            "decisions": copy.deepcopy(self.decisions),
            "artifacts": copy.deepcopy(list(self.store.items.values())),
            "inboxes": copy.deepcopy(self.mailbox.snapshot()),
            "coder": coder,
            "has_model": self.model is not None,
        }

    @classmethod
    def resume(
        cls,
        run_id: str,
        root: Path | None = None,
        workdir: Path | None = None,
        model=_UNSET,
        coder=_UNSET,
    ) -> "Engine":
        """从 run.db 恢复一场运行；终态也能恢复，只是不再推进。"""
        root = Path(root).resolve() if root else ROOT
        if workdir is not None:
            folder = Path(workdir).resolve()
        else:
            path = persistence.find_run(run_id, root / "workspace")
            if path is None:
                raise FileNotFoundError(f"没有找到 {run_id} 的 run.db")
            folder = path.parent
        snapshot = persistence.load_snapshot(persistence.db_path(folder), run_id)
        if snapshot is None:
            raise FileNotFoundError(f"没有找到 {run_id} 的快照")
        return cls._restore(snapshot, root, model, coder)

    @classmethod
    def _restore(cls, snapshot: dict, root: Path, model, coder) -> "Engine":
        data = snapshot.get("scenario") or {}
        mode = str(data.get("mode") or "")
        if mode == "live":
            scenario = live_scenario(str(data.get("brief") or ""))
        else:
            scenario = load_scenario(str(data.get("id") or "harbor"), root)
        scenario.max_beats = int(data.get("max_beats") or scenario.max_beats)
        harness = load_harness(REGISTRY, root, scenario.agents)
        workdir = Path(str(snapshot.get("workdir") or "")).resolve()
        if not workdir.is_dir():
            raise FileNotFoundError(f"运行目录不存在：{workdir}")
        if coder is _UNSET:
            info = snapshot.get("coder") or {}
            command = list(info.get("command") or [])
            if command:
                coder = ExternalCoder(command)
            elif scenario.mode == "menu":
                coder = ScriptedCoder(scenario.recorded)
            else:
                coder = None
        engine = cls(scenario, harness, workdir, str(snapshot["id"]), coder)
        engine.owner = str(snapshot.get("owner") or "local")
        engine.root = root
        engine.store = ArtifactStore.from_records(snapshot.get("artifacts") or [])
        engine.bus.boxes = {
            agent_id: copy.deepcopy((snapshot.get("inboxes") or {}).get(agent_id) or [])
            for agent_id in harness.agents
        }
        engine.seq = int(snapshot.get("seq") or 0)
        engine.paused_agents = set(snapshot.get("paused_agents") or [])
        engine.timeline = copy.deepcopy(snapshot.get("timeline") or [])
        engine.beats = copy.deepcopy(snapshot.get("beats") or [])
        engine.decisions = copy.deepcopy(snapshot.get("decisions") or [])
        engine.sent_kinds = dict(snapshot.get("sent_kinds") or {})
        engine.requirements = copy.deepcopy(snapshot.get("requirements") or [])
        engine.questions = copy.deepcopy(snapshot.get("questions") or [])
        engine.answered_decisions = set(snapshot.get("answered_decisions") or [])
        engine.spec = copy.deepcopy(snapshot.get("spec"))
        engine.adr = copy.deepcopy(snapshot.get("adr"))
        engine.pins = copy.deepcopy(snapshot.get("pins") or [])
        engine.scratch = copy.deepcopy(snapshot.get("scratch") or {})
        engine.gate_ok = bool(snapshot.get("gate_ok"))
        engine.beat_no = int(snapshot.get("beat_no") or 0)
        engine.tick_code_rev = int(snapshot.get("tick_code_rev") or 0)
        engine.stage = str(snapshot.get("stage") or "pending")
        engine.stage_log = list(snapshot.get("stage_log") or [])
        engine.status = str(snapshot.get("status") or "ready")
        engine.reason = str(snapshot.get("reason") or "")
        engine.relaxed = bool(snapshot.get("relaxed"))
        engine.faults = dict(snapshot.get("faults") or {})
        engine._beat = None
        if model is _UNSET:
            if snapshot.get("has_model"):
                model = OpenAIClient.from_env()
                if model is None:
                    raise RuntimeError(
                        "续跑需要模型配置：HELIX_MODEL_BASE_URL、HELIX_MODEL_API_KEY、HELIX_MODEL_NAME"
                    )
            else:
                model = None
        engine.model = model
        return engine

    def public_state(self) -> dict:
        return {
            "id": self.id,
            "scenario": {"id": self.scenario.id, "name": self.scenario.name, "tagline": self.scenario.tagline},
            "status": self.status,
            "reason": self.reason,
            "stage": self.stage,
            "stages": [{"id": key, "label": label} for key, label in STAGES],
            "stage_log": list(self.stage_log),
            "queue": [
                {
                    "dispute_id": item["id"],
                    "kind": item["kind"],
                    "topic": item["topic"],
                    "summary": item["summary"],
                    "parties": list(item.get("parties") or []),
                    "attempts": int(item.get("attempts") or 0),
                }
                for item in arbiter.open_items(self)
            ],
            "disputes": arbiter.items(self),
            "inboxes": self.mailbox.snapshot(),
            "beats": self.beats,
            "conductor_paused": self.conductor_paused,
            "paused_agents": sorted(self.paused_agents),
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
                    "order": agent.order,
                    "decider": agent.decider,
                    "pause_target": agent.pause_target,
                }
                for agent in self.harness.agents.values()
            ],
            "tasks": self.tasks,
            "gate": self.scenario.gate,
            "labels": KIND_LABELS,
            "pending": _pending(self),
        }


def _pending(run) -> list[dict]:
    if run.scenario.mode != "live":
        return []
    from helix.live import open_questions

    return open_questions(run)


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
