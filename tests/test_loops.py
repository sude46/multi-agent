"""严格多 Agent：同一拍、测试先于代码、定向打回、停掉调度员仍能验收。"""

from helix.engine import Engine
from helix.harness import load_harness
from helix.loop import tick_agent
from helix.skillbook import REGISTRY


def _lanes(beat):
    return {lane["agent"]: lane for lane in beat["lanes"]}


def test_harness_moves_the_gate_off_the_conductor():
    harness = load_harness(REGISTRY)
    assert "stage.set" not in harness.agent("conductor").tool_names
    assert "gate.evaluate" not in harness.agent("conductor").tool_names
    assert "gate.evaluate" in harness.agent("architect").tool_names
    write_tests = next(skill for skill in harness.agent("verifier").skills if skill.id == "write_tests")
    run_tests = next(skill for skill in harness.agent("verifier").skills if skill.id == "run_tests")
    assert "test.run" not in write_tests.tools
    assert "code.write" not in run_tests.tools


def test_same_beat_writes_tests_before_code_and_accepts(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]

    together = []
    for beat in state["beats"]:
        lanes = _lanes(beat)
        if lanes["verifier"]["action"] == "write_tests" and lanes["implementer"]["action"] == "draft":
            together.append((beat["beat"], lanes))
    assert len(together) == 1
    beat_no, lanes = together[0]
    assert lanes["verifier"]["code_rev_before"] == 0
    assert all(trace["tool"] != "test.run" for trace in lanes["verifier"]["trace"])
    assert all(
        not (trace["tool"] == "artifact.read" and trace["summary"].get("id") == "code")
        for trace in lanes["verifier"]["trace"]
    )
    assert lanes["verifier"]["skill"] == "write_tests"
    assert lanes["implementer"]["skill"] == "draft"

    messages = [item for item in state["timeline"] if item["type"] == "message" and item.get("message")]
    critiques = [item for item in messages if item["message"]["kind"] == "critique"]
    assert len(critiques) == 1
    assert critiques[0]["message"]["to"] == "implementer"
    assert critiques[0]["message"]["from"] == "verifier"
    assert "test_sale_releases_capacity" in critiques[0]["message"]["payload"]["failures"]

    critique_beat = critiques[0]["beat"]
    assert critique_beat > beat_no
    for beat in state["beats"]:
        if beat["beat"] < critique_beat:
            continue
        lanes = _lanes(beat)
        assert lanes["analyst"]["action"] == "idle"
        assert lanes["architect"]["action"] == "idle"

    elicit = [lane for beat in state["beats"] for lane in beat["lanes"] if lane["action"] == "elicit"]
    assert len(elicit) == 1
    runs = [
        trace
        for item in state["timeline"]
        for trace in item.get("trace") or []
        if trace["tool"] == "test.run"
    ]
    assert runs[0]["summary"]["passed"] is False
    assert "test_sale_releases_capacity" in runs[0]["summary"]["failed"]
    assert runs[-1]["summary"]["passed"] is True


def test_paused_conductor_still_reaches_acceptance(tmp_path):
    engine = Engine.start(workdir=tmp_path)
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
        assert "暂停" in lane["because"]
    messages = [item for item in state["timeline"] if item["type"] == "message" and item.get("message")]
    assert not any(item["message"]["from"] == "conductor" and item["message"]["kind"] == "task" for item in messages)


def test_second_repair_stops_without_a_new_elicit(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    engine.scratch.setdefault("implementer", {})["repairs"] = 1
    message = engine.new_message(
        frm="verifier",
        to="implementer",
        kind="critique",
        intent="仍失败",
        payload={"summary": "修复后仍失败", "failures": ["test_sale_releases_capacity"]},
        caused_by="dec-verifier-1",
        refs=[],
        expects=None,
        bootstrap=False,
    )
    engine.mailbox.deliver(message)
    engine.status = "running"
    engine.beat_no = 1
    tick_agent(engine, "implementer")
    assert engine.status == "failed"
    assert "修复" in engine.reason
    assert not any(item.get("action") == "elicit" for item in engine.timeline)
