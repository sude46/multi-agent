from helix.intake import apply_answers, initial_prd
from helix.scenario import ROOT, load_scenario


def _spec():
    scenario = load_scenario()
    domain = scenario.domain
    prd = initial_prd(scenario.data, "术语", ["requirement-rubric"])
    answers = []
    for qid, raw in scenario.oracle["answers"].items():
        item = dict(raw)
        item["question_id"] = qid
        answers.append(item)
    updated, decisions = apply_answers(
        {"requirements": prd["requirements"], "open_questions": prd["open_questions"], "summary": ""},
        answers,
    )
    capacity = (ROOT / "agents" / "architect" / "knowledge" / "capacity-patterns.md").read_text(encoding="utf-8")
    explain = (ROOT / "agents" / "architect" / "knowledge" / "explainability.md").read_text(encoding="utf-8")
    spec, _adr = domain.build_spec(updated["requirements"], decisions, capacity, explain, scenario.capacity_kg)
    return spec, domain


def _load(source: str):
    namespace: dict = {}
    exec(compile(source, "ledger.py", "exec"), namespace)
    return namespace["Ledger"]


def _used_after_sale(ledger_cls) -> int:
    ledger = ledger_cls(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 400, "05:10")
    ledger.bid(first["data"]["lot_id"], "甲", 5000, 10)
    done = ledger.settle(first["data"]["lot_id"])
    assert done["reason"] == "WIN"
    return done["data"]["used_kg"]


def test_release_flag_changes_sale_capacity():
    spec, domain = _spec()
    draft = domain.render_ledger(spec, release_on_settle=False, skill_id="draft")
    repaired = domain.render_ledger(spec, release_on_settle=True, skill_id="repair")
    assert draft.count('self.used_kg -=') == 1
    assert repaired.count("self.used_kg -=") == 2
    assert "初稿遗漏" in draft
    assert _used_after_sale(_load(draft)) == 400
    assert _used_after_sale(_load(repaired)) == 0
