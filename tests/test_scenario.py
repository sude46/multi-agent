import pytest

from helix.scenario import IntakeError, load_scenario, validate_scenario


def test_harbor_scenario_is_consistent():
    scenario = load_scenario()
    assert scenario.capacity_kg == 1000
    blocked = [item for item in scenario.data["requirements"] if item["status"] == "blocked"]
    assert len(blocked) == 6
    assert {item["id"] for item in scenario.data["questions"]} == {"Q_tie", "Q_split", "Q_capacity", "Q_revise"}
    assert "stakeholder" not in scenario.brief


def test_broken_anchor_is_rejected():
    scenario = load_scenario()
    data = scenario.data
    data["requirements"][0]["anchor"] = "这句话不在委托书里"
    with pytest.raises(IntakeError):
        validate_scenario(data, scenario.brief, scenario.oracle)
