"""通用性回归：新增 Agent 与场景只靠声明，不改内核也能跑到验收。"""

from helix.engine import Engine
from helix.harness import load_harness
from helix.scheduler import order
from helix.skillbook import REGISTRY
from helix.task import evaluate_contract


def test_new_agent_is_loaded_from_declarations():
    harness = load_harness(REGISTRY)
    assert "auditor" in harness.agents
    agent = harness.agent("auditor")
    assert agent.decider == "replay"
    assert agent.order == 60
    assert "test.run" in agent.tool_names
    assert any("code" in skill.consumes for skill in agent.skills)


def test_new_scenario_accepts_without_kernel_changes(tmp_path):
    engine = Engine.start("streak", workdir=tmp_path)
    assert "auditor" in order(engine)
    state = engine.play()
    assert state["status"] == "accepted", state["reason"]
    auditor_actions = [
        lane["action"]
        for beat in state["beats"]
        for lane in beat["lanes"]
        if lane["agent"] == "auditor"
    ]
    assert "run_tests" in auditor_actions
    assert (tmp_path / "src" / "streak.py").is_file()
    report = next(item for item in state["artifacts"] if item["id"] == "report")
    assert report["title"] == "签到验收报告"


def test_scenario_roster_isolates_teams(tmp_path):
    harbor = Engine.start("harbor", workdir=tmp_path / "harbor")
    assert "auditor" not in harbor.harness.agents
    assert order(harbor) == ["conductor", "analyst", "architect", "verifier", "implementer"]
    streak = Engine.start("streak", workdir=tmp_path / "streak")
    assert order(streak)[-1] == "auditor"


def test_task_contract_is_checked_at_acceptance(tmp_path):
    artifacts = [{"id": "code", "slices": {"path": "src/streak.py"}}]
    task = {"requires": ["code", "verification"], "checks": []}
    missing = evaluate_contract(task, artifacts)
    assert missing["ok"] is False
    assert any("verification" in error for error in missing["errors"])

    engine = Engine.start("streak", workdir=tmp_path / "streak")
    assert engine.tasks and engine.tasks[0]["id"] == "accept-streak"
    engine.tasks = [{"id": "bad", "requires": ["不会存在的工件"], "checks": []}]
    state = engine.play()
    assert state["status"] == "failed"
    assert "验收契约" in state["reason"]
