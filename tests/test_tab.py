"""分账菜单场：没有港记模板，开发把任务交给编码代理。"""

import json
import sys

from helix.coder import ExternalCoder
from helix.engine import Engine
from helix.scenario import load_scenario


def _lanes(beat):
    return {lane["agent"]: lane for lane in beat["lanes"]}


def test_tab_same_beat_and_delegate_then_accepts(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("分账场不能调用港记的代码模板")

    harbor = load_scenario("harbor").domain
    monkeypatch.setattr(harbor, "render_ledger", boom)
    monkeypatch.setattr(harbor, "render_tests", boom)
    engine = Engine.start("tab", workdir=tmp_path)
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]

    together = []
    for beat in state["beats"]:
        lanes = _lanes(beat)
        if lanes["verifier"]["action"] == "write_tests" and lanes["implementer"]["action"] == "delegate":
            together.append(lanes)
    assert len(together) == 1
    lanes = together[0]
    assert lanes["verifier"]["code_rev_before"] == 0
    assert all(trace["tool"] != "test.run" for trace in lanes["verifier"]["trace"])
    assert all(trace["tool"] != "code.write" for trace in lanes["implementer"]["trace"])
    assert any(trace["tool"] == "code.delegate" and trace["ok"] for trace in lanes["implementer"]["trace"])

    messages = [item for item in state["timeline"] if item["type"] == "message" and item.get("message")]
    critiques = [item for item in messages if item["message"]["kind"] == "critique"]
    assert len(critiques) == 1
    assert critiques[0]["message"]["to"] == "implementer"
    assert "test_remainder_to_first" in critiques[0]["message"]["payload"]["failures"]
    critique_beat = critiques[0]["beat"]
    for beat in state["beats"]:
        if beat["beat"] < critique_beat:
            continue
        lanes = _lanes(beat)
        assert lanes["analyst"]["action"] == "idle"
        assert lanes["architect"]["action"] == "idle"

    source = (tmp_path / "src" / "split_bill.py").read_text(encoding="utf-8")
    assert "amounts[0] +=" in source
    assert "render_ledger" not in source
    runs = [
        trace
        for item in state["timeline"]
        for trace in item.get("trace") or []
        if trace["tool"] == "test.run"
    ]
    assert runs[0]["summary"]["passed"] is False
    assert runs[-1]["summary"]["passed"] is True


def test_paused_conductor_still_splits_the_tab(tmp_path):
    engine = Engine.start("tab", workdir=tmp_path)
    first = engine.beat()
    assert any(pin["key"] == "mission" for pin in first["pins"])
    engine.conductor_paused = True
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]
    for beat in state["beats"]:
        lane = _lanes(beat)["conductor"]
        if beat["beat"] == 1:
            assert lane["action"] == "pin"
            continue
        assert lane["action"] == "idle"


def test_architect_cannot_ask_the_stakeholder_from_the_menu(tmp_path):
    engine = Engine.start("tab", workdir=tmp_path)
    engine.scenario.brain_steps = [
        {
            "id": "bad",
            "agent": "architect",
            "action": "answer",
            "because": "越权",
            "when": {"inbox_kind": "clarify"},
            "tools": ["stakeholder.ask"],
        }
    ]
    engine.mailbox.deliver(
        engine.new_message(
            frm="analyst",
            to="architect",
            kind="clarify",
            intent="请示",
            payload={"question_ids": ["Q_light"], "questions": []},
            caused_by="dec-analyst-1",
            refs=[],
            expects={"kind": "clarify_reply"},
            bootstrap=False,
        )
    )
    engine.status = "running"
    state = engine.beat()
    architect = _lanes(state["beats"][-1])["architect"]
    assert architect["action"] == "answer"
    assert any(trace["tool"] == "stakeholder.ask" and trace["ok"] is False for trace in architect["trace"])
    assert state["status"] == "failed"


def test_external_coder_receives_spec_and_failures(tmp_path):
    script = tmp_path / "fake_coder.py"
    script.write_text(
        "\n".join(
            [
                "import json, sys",
                "from pathlib import Path",
                "root = Path(sys.argv[1])",
                "task = json.loads((root / '.helix_task.json').read_text(encoding='utf-8'))",
                "assert task['spec']['name'] == 'SplitBill'",
                "assert 'test_remainder_to_first' in task['failures']",
                "assert task['instruction']",
                "print(json.dumps({'files': [{'path': 'src/split_bill.py', 'content': 'def split_bill():\\n    return task\\n'}]}))",
            ]
        ),
        encoding="utf-8",
    )
    work = tmp_path / "repo"
    (work / "src").mkdir(parents=True)
    task = {
        "instruction": "在当前工作目录实现方案。只提交 src/ 下的文件。",
        "spec": {"name": "SplitBill"},
        "failures": ["test_remainder_to_first"],
        "excerpt": "assert 36",
    }
    (work / ".helix_task.json").write_text(json.dumps(task), encoding="utf-8")
    result = ExternalCoder([sys.executable, str(script)], name="fake-opencode").write(work, task)
    assert result["coder"] == "fake-opencode"
    assert result["files"][0]["path"] == "src/split_bill.py"
