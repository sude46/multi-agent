"""工具闸门。技能只能用自己列出的工具，而且不能超出角色允许名单。"""

from __future__ import annotations

import json
import re
import sys

from helix import sandbox
from helix.coder import CoderError
from helix.context import Budget, marks
from helix.gate import evaluate_gate, evaluate_gate_spec
from helix.protocol import ProtocolError


class Box:
    def __init__(
        self,
        run: object,
        agent,
        skill: dict,
        budget: Budget,
        current: dict | None,
        decision_id: str = "",
        force_initiative: bool = False,
    ) -> None:
        self.run = run
        self.agent = agent
        self.skill = skill
        self.budget = budget
        self.current = current
        self.decision_id = decision_id
        self.force_initiative = force_initiative
        self.trace: list[dict] = []
        self.outgoing: list[dict] = []
        self.notices: list[dict] = []
        self.agent_id = agent.id
        self.domain = run.scenario.domain
        self.scenario = run.scenario

    @property
    def scratch(self) -> dict:
        return self.run.scratch.setdefault(self.agent_id, {})

    def _grant(self, name: str) -> dict | None:
        if len(self.trace) >= 16:
            self._note(name, False, {"error": "本回合工具调用过多"})
            return None
        if name not in (self.skill.get("tools") or []):
            self._note(name, False, {"error": f"这个技能不能使用 {name}"})
            return None
        allowed = {item["name"]: item for item in self.agent.tools}
        if name not in allowed:
            self._note(name, False, {"error": f"这个角色不能使用 {name}"})
            return None
        return allowed[name]

    def _denied(self) -> dict:
        return {"ok": False, "error": self.trace[-1]["summary"]["error"], "data": None}

    def _note(self, name: str, ok: bool, summary: dict, cost: int = 0) -> None:
        self.trace.append({"tool": name, "ok": ok, "summary": summary, "cost": cost})

    def read(self, art_id: str, slice_name: str | None = None) -> dict:
        if self._grant("artifact.read") is None:
            return self._denied()
        try:
            value = self.run.store.read(art_id, slice_name)
        except KeyError:
            self._note("artifact.read", False, {"id": art_id, "slice": slice_name, "error": "没有这个切片"})
            return {"ok": False, "error": "没有这个切片", "data": None}
        cost = marks(value)
        ok, reason = self.budget.try_read(cost)
        label = slice_name or "full"
        if not ok:
            self._note("artifact.read", False, {"id": art_id, "slice": label, "marks": cost, "error": reason})
            return {"ok": False, "error": reason, "data": None, "cost": cost}
        self._note("artifact.read", True, {"id": art_id, "slice": label, "marks": cost}, cost)
        return {"ok": True, "error": "", "data": value, "cost": cost}

    def publish(self, art_id: str, kind: str, title: str, body: object) -> dict:
        if self._grant("artifact.publish") is None:
            return self._denied()
        self.run.check_ownership(self.agent_id, art_id)
        self.run.check_artifact(art_id, body)
        record = self.run.store.publish(art_id, kind, title, body)
        self.run.sync_artifact(record)
        summary = {"id": art_id, "kind": kind, "rev": record["rev"], "marks": marks(body)}
        self._note("artifact.publish", True, summary)
        return {"ok": True, "error": "", "data": summary}

    def patch(self, art_id: str, fields: dict) -> dict:
        if self._grant("artifact.patch") is None:
            return self._denied()
        self.run.check_ownership(self.agent_id, art_id)
        existing = self.run.store.items.get(art_id)
        if existing is not None and isinstance(existing.get("body"), dict):
            self.run.check_artifact(art_id, {**existing["body"], **fields})
        try:
            record = self.run.store.patch(art_id, fields)
        except KeyError:
            self._note("artifact.patch", False, {"id": art_id, "error": "没有这个工件"})
            return {"ok": False, "error": "没有这个工件", "data": None}
        self.run.sync_artifact(record)
        summary = {"id": art_id, "rev": record["rev"], "fields": sorted(fields)}
        self._note("artifact.patch", True, summary)
        return {"ok": True, "error": "", "data": summary}

    def pin(self, key: str, text: str) -> dict:
        if self._grant("context.pin") is None:
            return self._denied()
        self.run.pins = [item for item in self.run.pins if item["key"] != key]
        self.run.pins.append({"key": key, "text": text, "by": self.agent_id})
        self._note("context.pin", True, {"key": key})
        return {"ok": True, "error": "", "data": {"key": key}}

    def search(self, query: str) -> dict:
        if self._grant("knowledge.search") is None:
            return self._denied()
        best = None
        best_score = -1
        for doc in self.agent.knowledge:
            hay = "\n".join([doc.title, doc.body, " ".join(doc.tags)])
            parts = [part for part in re.split(r"[\s,，。；、]+", query) if part]
            score = sum(1 for part in parts if part in hay)
            if query and query in hay:
                score += 2
            if score > best_score or (score == best_score and best is not None and doc.id < best.id):
                best = doc
                best_score = score
        if best is None or best_score <= 0:
            self._note("knowledge.search", False, {"query": query, "error": "知识库里没有对上的条目"})
            return {"ok": False, "error": "知识库里没有对上的条目", "data": None}
        excerpt = best.body.strip()
        cost = marks(excerpt)
        ok, reason = self.budget.try_read(cost)
        if not ok:
            self._note("knowledge.search", False, {"query": query, "error": reason})
            return {"ok": False, "error": reason, "data": None}
        data = {"id": best.id, "title": best.title, "excerpt": excerpt, "score": best_score}
        self._note("knowledge.search", True, {"query": query, "id": best.id, "title": best.title}, cost)
        return {"ok": True, "error": "", "data": data}

    def ask(self, question_ids: list[str]) -> dict:
        if self._grant("stakeholder.ask") is None:
            return self._denied()
        answers = []
        for qid in question_ids:
            raw = self.scenario.oracle["answers"].get(qid)
            if raw is None:
                self._note("stakeholder.ask", False, {"error": f"委托方没有 {qid} 的口径"})
                return {"ok": False, "error": f"委托方没有 {qid} 的口径", "data": None}
            item = dict(raw)
            item["question_id"] = qid
            answers.append(item)
        self._note(
            "stakeholder.ask",
            True,
            {"question_ids": list(question_ids), "decision_ids": [item["decision_id"] for item in answers]},
        )
        return {"ok": True, "error": "", "data": {"answers": answers}}

    def record_decision(self, decision: dict) -> dict:
        if self._grant("decision.record") is None:
            return self._denied()
        required = ["id", "topic", "question_id", "choice", "label", "rationale"]
        if any(not decision.get(key) for key in required):
            self._note("decision.record", False, {"error": "裁决字段不完整"})
            return {"ok": False, "error": "裁决字段不完整", "data": None}
        if any(item["id"] == decision["id"] for item in self.run.decisions):
            self._note("decision.record", False, {"id": decision["id"], "error": "重复裁决"})
            return {"ok": False, "error": "重复裁决", "data": None}
        stored = {key: decision[key] for key in required}
        self.run.decisions.append(stored)
        self._note("decision.record", True, {"id": stored["id"], "choice": stored["choice"]})
        return {"ok": True, "error": "", "data": stored}

    def write_code(self, path: str, content: str, marker: str = "") -> dict:
        grant = self._grant("code.write")
        if grant is None:
            return self._denied()
        ok, error = _check_path(self.run.workdir, path, grant.get("path_prefix"))
        if not ok:
            self._note("code.write", False, {"path": path, "error": error})
            return {"ok": False, "error": error, "data": None}
        target = sandbox.resolve_in_root(self.run.workdir, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        # 文件变了，旧的重复动作计数就作废；下一拍重跑测试不算原地打转。
        scratch = self.run.scratch.setdefault(self.agent_id, {})
        scratch["repeat_key"] = ""
        scratch["repeat_count"] = 0
        self._note("code.write", True, {"path": path, "marks": marks(content), "marker": marker})
        return {"ok": True, "error": "", "data": {"path": path}}

    def delegate(self, task: dict) -> dict:
        grant = self._grant("code.delegate")
        if grant is None:
            return self._denied()
        coder = getattr(self.run, "coder", None)
        if coder is None:
            error = "这场没有编码代理。要接外部命令，配置 HELIX_CODER_COMMAND"
            self._note("code.delegate", False, {"error": error})
            return {"ok": False, "error": error, "data": None}
        task_path = self.run.workdir / ".helix_task.json"
        task_path.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            result = coder.write(self.run.workdir, task)
        except CoderError as exc:
            self._note("code.delegate", False, {"error": str(exc)})
            return {"ok": False, "error": str(exc), "data": None}
        paths = []
        for item in result.get("files") or []:
            ok, error = _check_path(self.run.workdir, item["path"], grant.get("path_prefix"))
            if not ok:
                self._note("code.delegate", False, {"path": item["path"], "error": error})
                return {"ok": False, "error": error, "data": None}
            target = sandbox.resolve_in_root(self.run.workdir, item["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item["content"], encoding="utf-8")
            paths.append(item["path"])
        summary = {
            "coder": result.get("coder") or getattr(coder, "name", "coder"),
            "paths": paths,
            "failures": list(task.get("failures") or []),
        }
        self._note("code.delegate", True, summary)
        return {"ok": True, "error": "", "data": summary}

    def read_code(self, path: str) -> dict:
        grant = self._grant("code.read")
        if grant is None:
            return self._denied()
        ok, error = _check_path(self.run.workdir, path, grant.get("path_prefix"))
        if not ok:
            self._note("code.read", False, {"path": path, "error": error})
            return {"ok": False, "error": error, "data": None}
        target = sandbox.resolve_in_root(self.run.workdir, path)
        if not target.exists():
            self._note("code.read", False, {"path": path, "error": "文件不存在"})
            return {"ok": False, "error": "文件不存在", "data": None}
        content = target.read_text(encoding="utf-8")
        cost = marks(content)
        allowed, reason = self.budget.try_read(cost)
        if not allowed:
            self._note("code.read", False, {"path": path, "error": reason})
            return {"ok": False, "error": reason, "data": None}
        self._note("code.read", True, {"path": path, "marks": cost}, cost)
        return {"ok": True, "error": "", "data": content}

    def run_tests(self, path: str) -> dict:
        grant = self._grant("test.run")
        if grant is None:
            return self._denied()
        ok, error = _check_path(self.run.workdir, path, grant.get("path_prefix"))
        if not ok:
            self._note("test.run", False, {"path": path, "error": error})
            return {"ok": False, "error": error, "data": None}
        remaining = int(self.run.faults.get("test_run_failures") or 0)
        if remaining > 0:
            # 评测用的失败注入：不执行 pytest，直接交回一次失败，验证修复链路。
            self.run.faults["test_run_failures"] = remaining - 1
            data = {
                "passed": False,
                "exit_code": 1,
                "failed": ["test_injected_failure"],
                "excerpt": "AssertionError: 注入的测试失败（评测用）",
            }
            self._note("test.run", False, {"path": path, "injected": True, **data})
            return {"ok": True, "error": "", "data": data}
        try:
            result = sandbox.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    path,
                    "-p",
                    "no:cacheprovider",
                    "--tb=short",
                ],
                cwd=self.run.workdir,
                root=self.run.workdir,
                timeout=60,
                env={
                    "PYTHONPATH": str(self.run.workdir / "src"),
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONIOENCODING": "utf-8",
                },
            )
        except (sandbox.SandboxError, OSError) as exc:
            data = {"passed": False, "exit_code": -1, "failed": [], "excerpt": f"测试起不来：{exc}"}
            self._note("test.run", False, {"path": path, **data})
            return {"ok": True, "error": "", "data": data}
        if result["timed_out"]:
            data = {"passed": False, "exit_code": -1, "failed": [], "excerpt": "测试超过 60 秒"}
        else:
            output = ((result["stdout"] or "") + ("\n" + result["stderr"] if result["stderr"] else "")).strip()
            failed = list(dict.fromkeys(re.findall(r"::(test_[A-Za-z0-9_]+)", output)))
            excerpt = output[-1500:]
            data = {
                "passed": result["returncode"] == 0,
                "exit_code": result["returncode"],
                "failed": failed,
                "excerpt": excerpt,
            }
        self._note("test.run", True, {"path": path, "passed": data["passed"], "failed": data["failed"], "exit_code": data["exit_code"], "excerpt": data["excerpt"]})
        return {"ok": True, "error": "", "data": data}

    def set_stage(self, name: str) -> dict:
        if self._grant("stage.set") is None:
            return self._denied()
        if name not in self.run.stage_names:
            self._note("stage.set", False, {"name": name, "error": "未知阶段"})
            return {"ok": False, "error": "未知阶段", "data": None}
        self.run.stage = name
        self.run.stage_log.append(name)
        self._note("stage.set", True, {"name": name})
        self.notice(f"进入{self.run.stage_labels[name]}")
        return {"ok": True, "error": "", "data": {"name": name}}

    def gate(self) -> dict:
        if self._grant("gate.evaluate") is None:
            return self._denied()
        gate_spec = getattr(self.scenario, "gate", None)
        if gate_spec:
            result = evaluate_gate_spec(
                gate_spec,
                requirements=self.run.requirements,
                spec=self.run.spec,
                adr=self.run.adr,
                decisions=self.run.decisions,
                questions=self.run.questions,
                artifacts={record["id"] for record in self.run.store.index()},
            )
        else:
            result = evaluate_gate(
                self.run.requirements,
                self.run.spec,
                self.run.adr,
                self.run.decisions,
                questions=self.run.questions,
            )
        self._note("gate.evaluate", result["ok"], {"ok": result["ok"], "errors": result["errors"]})
        if result["ok"]:
            self.notice(f"门禁通过：{len(self.run.requirements)} 条需求都有组件与测试映射")
        return {"ok": True, "error": "", "data": result}

    def stats(self) -> dict:
        if self._grant("run.stats") is None:
            return self._denied()
        data = {
            "clarifications": sum(1 for item in self._messages() if item["kind"] == "clarify"),
            "repairs": self.run.scratch.get("implementer", {}).get("repairs", 0),
            "decisions": [item["id"] for item in self.run.decisions],
            "stage": self.run.stage,
        }
        self._note("run.stats", True, {"clarifications": data["clarifications"], "repairs": data["repairs"], "decisions": data["decisions"]})
        return {"ok": True, "error": "", "data": data}

    def _messages(self) -> list[dict]:
        found = [item["message"] for item in self.run.timeline]
        found.extend(self.outgoing)
        found.extend(self.notices)
        return found

    def emit(
        self,
        *,
        to: str,
        kind: str,
        intent: str,
        payload: dict,
        refs: list | None = None,
        expects: dict | None = None,
    ) -> dict:
        outgoing = dict(payload)
        initiative = self.force_initiative or self.current is None
        if self.current and self.current.get("expects") and kind != "escalate" and not initiative:
            expected = self.current["expects"].get("kind")
            if expected and kind != expected:
                raise ProtocolError(f"对方在等 {expected}，不能回 {kind}")
        if initiative:
            outgoing["initiative"] = True
            caused_by = self.decision_id
            if not caused_by:
                raise ProtocolError("主动发信缺少决定编号")
        else:
            caused_by = self.current["id"]
        message = self.run.new_message(
            frm=self.agent_id,
            to=to,
            kind=kind,
            intent=intent,
            payload=outgoing,
            caused_by=caused_by,
            refs=refs or [],
            expects=expects,
            bootstrap=bool(outgoing.get("bootstrap")),
        )
        self.outgoing.append(message)
        return message

    def fail(self, summary: str, detail: str = "") -> None:
        self.run.status = "failed"
        self.run.reason = summary
        self.notice(summary if not detail else f"{summary}：{detail}")

    def notice(self, intent: str, payload: dict | None = None) -> dict:
        body = dict(payload or {"text": intent})
        if self.current is None:
            body["initiative"] = True
            caused_by = self.decision_id or "dec-notice"
        else:
            caused_by = self.current["id"]
        message = self.run.new_message(
            frm=self.agent_id,
            to="*",
            kind="notice",
            intent=intent,
            payload=body,
            caused_by=caused_by,
            refs=[],
            expects=None,
            bootstrap=False,
        )
        self.notices.append(message)
        return message


def _check_path(workdir, path: str, prefix: str | None) -> tuple[bool, str]:
    raw = str(path or "").replace("\\", "/")
    if not raw:
        return False, "路径不能为空"
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        return False, "路径必须是工作目录内的相对路径"
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return False, "路径不能跳出工作目录"
    norm = "/".join(parts)
    if not norm:
        return False, "路径不能为空"
    base = prefix.replace("\\", "/").strip("/") if prefix else ""
    if base and norm != base and not norm.startswith(base + "/"):
        return False, f"这个角色只能写在 {prefix} 下"
    try:
        target = sandbox.resolve_in_root(workdir, norm)
        if base:
            allowed = sandbox.resolve_in_root(workdir, base)
            if target != allowed and not target.is_relative_to(allowed):
                return False, f"这个角色只能写在 {prefix} 下"
    except sandbox.SandboxError as exc:
        return False, str(exc)
    return True, ""
