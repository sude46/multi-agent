"""假模型把一场小委托做到验收。动作是安排好的，还不能叫通用。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from helix.engine import Engine
from helix.live import answer_live, open_questions
from helix.scenario import load_scenario

BRIEF = "写一个 greet(name)，返回「你好，名字」。逗号算不算，先不要假设。"


class Walk:
    def __init__(self) -> None:
        self.phase: dict[str, list[str]] = {}
        self.calls: list[str] = []

    def complete(self, system: str, user: str) -> str:
        del system
        view = json.loads(user)
        self.calls.append(view["role"])
        return json.dumps(self._choice(view), ensure_ascii=False)

    def _choice(self, view: dict) -> dict:
        role = view["role"]
        done = self.phase.setdefault(role, [])
        arts = {item["id"] for item in view["artifacts"]}
        decisions = {item["id"] if isinstance(item, dict) else item for item in view["decisions"]}
        if role == "analyst":
            if "prd" not in arts and "prd" not in done:
                done.append("prd")
                return _tool(
                    "artifact.publish",
                    {
                        "id": "prd",
                        "kind": "prd",
                        "title": "问候需求",
                        "body": {
                            "requirements": [
                                {
                                    "id": "R1",
                                    "title": "问候",
                                    "status": "blocked",
                                    "blocks": ["Q1"],
                                    "acceptance": "greet('弦枢') 返回 你好，弦枢",
                                }
                            ],
                            "open_questions": [
                                {
                                    "id": "Q1",
                                    "topic": "punctuation",
                                    "prompt": "问候里要不要保留中文逗号",
                                    "resolved": False,
                                    "blocks": ["R1"],
                                }
                            ],
                        },
                    },
                    "建立卷宗",
                )
            return _idle("卷宗已在")
        if role == "architect":
            if "prd" not in arts:
                return _idle("需求还没到")
            if "D-Q1" not in decisions:
                if "clarify" not in done:
                    done.append("clarify")
                    return {
                        "action": "emit",
                        "to": "analyst",
                        "kind": "clarify",
                        "intent": "逗号还没有裁决",
                        "payload": {"question_ids": ["Q1"]},
                        "expects": {"kind": "clarify_reply"},
                        "because": "不可逆口径不能假设",
                    }
                return _idle("等人答复")
            if "search" not in done:
                done.append("search")
                return _tool("knowledge.search", {"query": "分账"}, "先看自己的知识")
            if "spec" not in arts:
                done.append("spec")
                return _tool(
                    "artifact.publish",
                    {
                        "id": "spec",
                        "kind": "spec",
                        "title": "问候方案",
                        "body": {
                            "policies": {"punctuation": "保留中文逗号"},
                            "mappings": [{"req": "R1", "component": "greet", "test": "test_greet"}],
                            "knowledge_ids": ["splitting"],
                        },
                    },
                    "写下方案",
                )
            if "adr" not in arts:
                done.append("adr")
                return _tool(
                    "artifact.publish",
                    {
                        "id": "adr",
                        "kind": "adr",
                        "title": "问候的标点",
                        "body": {
                            "title": "问候的标点",
                            "decision_ids": ["D-Q1"],
                            "citation": "splitting",
                            "rejected": ["不加逗号"],
                        },
                    },
                    "写下被放弃的做法",
                )
            if "gate" not in done:
                done.append("gate")
                return _tool("gate.evaluate", {}, "核对门禁")
            return _idle("方案已经对齐")
        if role == "verifier":
            if "gate" not in self.phase.get("architect", []):
                return _idle("方案还没对齐")
            if "tests" not in done:
                done.append("tests")
                return _tool(
                    "code.write",
                    {
                        "path": "tests/test_greet.py",
                        "content": "from greet import greet\n\ndef test_greet():\n    assert greet('弦枢') == '你好，弦枢'\n",
                    },
                    "先写测试",
                )
            if "ran" not in done:
                done.append("ran")
                return _tool("test.run", {"path": "tests/test_greet.py"}, "跑测试")
            return _idle("测试已经跑过")
        if "tests" not in self.phase.get("verifier", []):
            return _idle("测试还没写")
        if "code" not in done:
            done.append("code")
            return _tool(
                "code.delegate",
                {"instruction": "实现 greet，保留中文逗号", "spec": {"component": "greet"}},
                "交给编码代理",
            )
        return _idle("代码已经交过")


class OnceCoder:
    def __init__(self) -> None:
        self.tasks: list[dict] = []

    def write(self, workdir: Path, task: dict) -> dict:
        del workdir
        self.tasks.append(task)
        return {
            "coder": "once",
            "files": [{"path": "src/greet.py", "content": "def greet(name: str) -> str:\n    return f'你好，{name}'\n"}],
        }


def _idle(because: str) -> dict:
    return {"action": "idle", "because": because}


def _tool(name: str, args: dict, because: str) -> dict:
    return {"action": "tool", "tool": name, "args": args, "because": because}


def test_page_reply_and_fake_model_reach_acceptance(monkeypatch, tmp_path: Path):
    def boom(*args, **kwargs):
        raise AssertionError("港记模板不能出现在这场里")

    harbor = load_scenario("harbor").domain
    monkeypatch.setattr(harbor, "render_ledger", boom)
    monkeypatch.setattr(harbor, "render_tests", boom)
    coder = OnceCoder()
    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=Walk(), coder=coder)
    answered = False
    for _ in range(12):
        if engine.status in ("accepted", "failed"):
            break
        pending = open_questions(engine)
        if pending and not answered:
            assert pending[0]["question_id"] == "Q1"
            assert engine.public_state()["pending"][0]["prompt"] == "问候里要不要保留中文逗号"
            answer_live(engine, "Q1", "comma", "保留中文逗号", "委托人要「你好，弦枢」")
            answered = True
            continue
        engine.beat()
    assert engine.status == "accepted", engine.reason
    assert answered
    assert engine.decisions[0]["id"] == "D-Q1"
    assert engine.requirements[0]["status"] == "confirmed"
    assert engine.store.items["report"]["title"] == "验收报告"
    assert "港记" not in engine.store.items["report"]["title"]
    same = [
        beat
        for beat in engine.beats
        if {lane["agent"]: lane["action"] for lane in beat["lanes"]}.get("verifier") == "code.write"
        and {lane["agent"]: lane["action"] for lane in beat["lanes"]}.get("implementer") == "code.delegate"
    ]
    assert len(same) == 1
    assert same[0]["lanes"][3]["code_rev_before"] == 0
    source = (engine.workdir / "src" / "greet.py").read_text(encoding="utf-8")
    assert "你好，{name}" in source
    assert coder.tasks and coder.tasks[0]["instruction"].startswith("实现 greet")
    critiques = [
        message
        for box in engine.mailbox.boxes.values()
        for message in box
        if message["kind"] == "critique"
    ]
    assert critiques == []
    with pytest.raises(ValueError, match="只有新委托"):
        answer_live(Engine.start("harbor", workdir=tmp_path / "harbor"), "Q1", "x", "y", "z")


def test_failed_tests_return_only_to_implementer(monkeypatch, tmp_path: Path):
    def boom(*args, **kwargs):
        raise AssertionError("港记模板不能出现在这场里")

    harbor = load_scenario("harbor").domain
    monkeypatch.setattr(harbor, "render_ledger", boom)
    monkeypatch.setattr(harbor, "render_tests", boom)

    class Once:
        ran = False

        def complete(self, system: str, user: str) -> str:
            del system
            role = json.loads(user)["role"]
            if role == "verifier" and not self.ran:
                self.ran = True
                return json.dumps(_tool("test.run", {"path": "tests/test_greet.py"}, "跑失败的测试"), ensure_ascii=False)
            return json.dumps(_idle("等"), ensure_ascii=False)

    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=Once(), coder=None)
    engine.gate_ok = True
    engine.spec = {"mappings": [{"req": "R1", "component": "greet", "test": "test_greet"}]}
    test_file = engine.workdir / "tests" / "test_greet.py"
    test_file.write_text("def test_greet():\n    assert False\n", encoding="utf-8")
    engine.beat()
    assert engine.status == "running"
    assert "report" not in engine.store.items
    critiques = [
        (agent, message)
        for agent, box in engine.mailbox.boxes.items()
        for message in box
        if message["kind"] == "critique"
    ]
    assert [agent for agent, _ in critiques] == ["implementer"]
    assert critiques[0][1]["payload"]["failures"] == ["test_greet"]


def test_answered_wording_is_shown_and_repeat_questions_are_refused(tmp_path: Path):
    seen: dict[str, str] = {}

    class Capture:
        def complete(self, system: str, user: str) -> str:
            del system
            view = json.loads(user)
            seen[view["role"]] = user
            if view["role"] == "architect":
                return json.dumps(
                    {
                        "action": "emit",
                        "to": "analyst",
                        "kind": "clarify",
                        "intent": "再问一次逗号",
                        "payload": {"question_ids": ["D-Q1"]},
                        "because": "只看见编号",
                    },
                    ensure_ascii=False,
                )
            return json.dumps(_idle("等"), ensure_ascii=False)

    engine = Engine.start_live(BRIEF, workdir=tmp_path / "live", model=Capture(), coder=None)
    asked = engine.new_message(
        frm="architect",
        to="analyst",
        kind="clarify",
        intent="逗号还没有裁决",
        payload={"question_ids": ["Q1"]},
        caused_by="m-seed",
        refs=[],
        expects={"kind": "clarify_reply"},
        bootstrap=False,
    )
    engine.mailbox.deliver(asked)
    answer_live(engine, "Q1", "comma", "保留中文逗号", "委托人要「你好，弦枢」")
    assert open_questions(engine) == []
    engine.beat()
    architect = next(lane for lane in engine.beats[-1]["lanes"] if lane["agent"] == "architect")
    assert architect["action"] == "refused"
    assert "D-Q1" in architect["because"]
    assert "保留中文逗号" in seen["architect"]
    assert open_questions(engine) == []
