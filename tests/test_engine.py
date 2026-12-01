import json

from helix.context import marks
from helix.engine import Engine


def test_full_run_accepts_after_one_remediation(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]
    assert state["stage"] == "accept"

    messages = [item for item in state["timeline"] if item["type"] == "message"]
    critiques = [item for item in messages if item["message"]["kind"] == "critique"]
    assert len(critiques) == 1
    assert critiques[0]["message"]["to"] == "implementer"
    assert "test_sale_releases_capacity" in critiques[0]["message"]["payload"]["failures"]

    clarifies = [item for item in messages if item["message"]["kind"] == "clarify"]
    assert len(clarifies) == 1
    assert clarifies[0]["message"]["from"] == "architect"
    assert clarifies[0]["message"]["to"] == "analyst"

    architect_turns = [item for item in messages if item["message"]["to"] == "architect"]
    assert architect_turns[0]["message"]["kind"] == "handoff"
    assert architect_turns[0]["message"]["from"] == "analyst"
    assert not any(
        item["message"]["from"] == "conductor" and item["message"]["kind"] == "task" for item in messages
    )
    first_pack = json.dumps(architect_turns[0]["pack"], ensure_ascii=False)
    assert "北港渔协档案用语" not in first_pack
    glossary = next(item for item in architect_turns[0]["pack"]["sections"] if item["name"] == "prd·glossary")
    assert glossary["included"] is False
    assert "自动装入" in glossary["reason"]
    assert architect_turns[1]["pack"]["decisions"]
    assert {item["id"] for item in architect_turns[1]["pack"]["decisions"]} == {
        "D_tie",
        "D_split",
        "D_capacity",
        "D_revise",
    }

    tool_uses = []
    for item in messages:
        for trace in item["trace"]:
            tool_uses.append((item["message"]["to"], trace))
    assert all(agent == "analyst" for agent, trace in tool_uses if trace["tool"] == "stakeholder.ask")
    runs = [trace for _agent, trace in tool_uses if trace["tool"] == "test.run"]
    assert runs[0]["summary"]["passed"] is False
    assert runs[-1]["summary"]["passed"] is True
    repair_turns = [item for item in messages if item["skill"] == "repair"]
    assert repair_turns
    assert any(trace["tool"] == "knowledge.search" and trace["ok"] for trace in repair_turns[0]["trace"])
    draft_turns = [item for item in messages if item["skill"] == "draft"]
    assert all(trace["tool"] != "knowledge.search" for trace in draft_turns[0]["trace"])

    code = next(item for item in state["artifacts"] if item["id"] == "code")
    assert code["body"]["source"].count("self.used_kg -=") == 2
    assert code["history"][0]["body"]["source"].count("self.used_kg -=") == 1
    prd = next(item for item in state["artifacts"] if item["id"] == "prd")
    assert marks(prd["body"]["glossary"]) > 1600
    assert marks(prd["body"]["requirements"]) < 1600

    last_pack = json.dumps(messages[-1]["pack"], ensure_ascii=False)
    assert "bootstrap" not in last_pack
    assert messages[-1]["pack"]["digest"]
