from helix.gate import evaluate_gate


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
