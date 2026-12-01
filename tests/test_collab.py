"""L2 协作：复核不收敛转仲裁，裁决后回到流程；未决问题挡门禁。"""

import json

import pytest

from helix import arbiter
from helix.engine import Engine
from helix.gate import evaluate_gate
from helix.protocol import ProtocolError
from helix.scheduler import dispatch


def _spec_adr():
    requirements = [{"id": "R1", "status": "confirmed", "blocks": []}]
    spec = {
        "mappings": [{"req": "R1", "component": "greet", "test": "test_greet"}],
        "policies": {"punctuation": {}},
        "knowledge_ids": ["k"],
    }
    adr = {"decision_ids": ["D1"], "citation": "k", "rejected": ["不加逗号"]}
    decisions = [{"id": "D1", "topic": "punctuation"}]
    return requirements, spec, adr, decisions


def test_same_failure_twice_opens_a_dispute(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    assert arbiter.note_failure(engine, ["test_keep"], {}) is False
    assert arbiter.note_failure(engine, ["test_keep"], {}) is True
    opened = arbiter.open_items(engine)
    assert len(opened) == 1
    assert opened[0]["kind"] == "critique_loop"
    assert engine.public_state()["queue"][0]["dispute_id"] == opened[0]["id"]
    assert "verifier" not in dispatch(engine)
    assert "implementer" not in dispatch(engine)


def test_arbitration_records_a_decision_and_resumes_the_edge(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    arbiter.note_failure(engine, ["test_keep"], {})
    arbiter.note_failure(engine, ["test_keep"], {})
    dispute = arbiter.open_items(engine)[0]
    arbiter.resolve(engine, dispute["id"], "fix_test", "按裁决修测试", "证据显示映射写错")
    assert any(item["id"] == f"A-{dispute['id']}" for item in engine.decisions)
    assert engine.mailbox.boxes["implementer"], "裁决后要把任务送回负责人"
    assert arbiter.open_items(engine) == []
    assert "implementer" in dispatch(engine)


def test_unresolved_question_blocks_the_gate():
    requirements, spec, adr, decisions = _spec_adr()
    assert evaluate_gate(requirements, spec, adr, decisions)["ok"] is True
    blocked = evaluate_gate(
        requirements,
        spec,
        adr,
        decisions,
        questions=[{"id": "Q1", "resolved": False, "blocks": ["R1"]}],
    )
    assert blocked["ok"] is False
    assert any("Q1" in error for error in blocked["errors"])


def test_fabricated_decision_ids_are_refused(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    with pytest.raises(ProtocolError):
        engine.new_message(
            frm="analyst",
            to="architect",
            kind="clarify_reply",
            intent="口头答应",
            payload={"decision_ids": ["D-FAKE"]},
            caused_by="m-1",
            refs=[],
            expects=None,
            bootstrap=False,
        )


def test_passing_tests_without_source_do_not_accept(tmp_path):
    class Runner:
        ran = False

        def complete(self, system, user):
            role = json.loads(user)["role"]
            if role == "verifier" and not self.ran:
                self.ran = True
                return json.dumps(
                    {"action": "tool", "tool": "test.run", "args": {"path": "tests/test_greet.py"}, "because": "跑"},
                    ensure_ascii=False,
                )
            return json.dumps({"action": "idle", "because": "等"}, ensure_ascii=False)

    engine = Engine.start_live("写个 greet", workdir=tmp_path / "live", model=Runner(), coder=None)
    engine.gate_ok = True
    tests = engine.workdir / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "test_greet.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    engine.beat()
    assert engine.status == "running"
    assert "report" not in engine.store.items
