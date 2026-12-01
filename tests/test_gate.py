from helix.engine import Engine
from helix.gate import evaluate_gate, evaluate_gate_spec


def test_gate_rejects_missing_mapping():
    requirements = [
        {"id": "R1", "status": "confirmed", "blocks": []},
        {"id": "R2", "status": "confirmed", "blocks": []},
    ]
    decisions = [{"id": "D_tie", "topic": "tie_break"}]
    spec = {
        "mappings": [{"req": "R1", "component": "Ledger.register", "test": "test_register"}],
        "policies": {},
        "knowledge_ids": [],
    }
    adr = {"decision_ids": [], "citation": "", "rejected": []}
    result = evaluate_gate(requirements, spec, adr, decisions)
    assert result["ok"] is False
    assert any("R2" in item for item in result["errors"])


def test_gate_spec_can_require_any_artifact():
    gate = {"requires": ["plan"], "predicates": []}
    common = {"requirements": [], "spec": None, "adr": None, "decisions": [], "questions": []}
    assert evaluate_gate_spec(gate, artifacts={"plan"}, **common)["ok"] is True
    missing = evaluate_gate_spec(gate, artifacts=set(), **common)
    assert missing["ok"] is False
    assert "plan" in missing["errors"][0]


def test_gate_spec_rejects_unknown_predicate():
    result = evaluate_gate_spec(
        {"predicates": ["nope"]},
        requirements=[],
        spec=None,
        adr=None,
        decisions=[],
        questions=[],
        artifacts=set(),
    )
    assert result["ok"] is False
    assert "nope" in result["errors"][0]


def test_scenarios_declare_their_own_gate(tmp_path):
    for name in ("harbor", "tab", "streak"):
        engine = Engine.start(name, workdir=tmp_path / name)
        assert engine.scenario.gate is not None
        assert engine.scenario.gate["requires"] == ["prd", "spec", "adr"]
        assert engine.public_state()["gate"]["requires"] == ["prd", "spec", "adr"]
