"""真模型路径上的硬规则：重复动作退回、下一步提示。"""

from helix.engine import Engine
from helix.live import _next_step, _repeat_guard, _validate


def _live(tmp_path) -> Engine:
    return Engine.start_live("demo", workdir=tmp_path / "live", model=object(), coder=None)


def _publish(engine: Engine, art_id: str, body: dict) -> None:
    record = engine.store.publish(art_id, art_id, art_id, body)
    engine.sync_artifact(record)


def test_repeat_guard_refuses_third_identical_action(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    agent = engine.harness.agents["architect"]
    assert _repeat_guard(engine, agent, "artifact.read", {"id": "spec"}) == ""
    assert _repeat_guard(engine, agent, "artifact.read", {"id": "spec"}) == ""
    assert "三次" in _repeat_guard(engine, agent, "artifact.read", {"id": "spec"})


def test_next_step_tells_analyst_to_publish_prd(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    agent = engine.harness.agents["analyst"]
    assert "发布 prd" in _next_step(engine, agent)


def test_next_step_walks_the_architect_from_spec_to_adr_to_gate(tmp_path):
    engine = _live(tmp_path)
    architect = engine.harness.agents["architect"]
    _publish(engine, "prd", {"requirements": [], "open_questions": []})
    assert "spec" in _next_step(engine, architect)
    _publish(engine, "spec", {"policies": {}, "mappings": []})
    assert "adr" in _next_step(engine, architect)
    _publish(engine, "adr", {"title": "t", "citation": "c", "rejected": []})
    assert "gate.evaluate" in _next_step(engine, architect)


def test_next_step_sends_the_verifier_to_write_tests_after_gate(tmp_path):
    engine = _live(tmp_path)
    engine.gate_ok = True
    (engine.workdir / "src" / "demo.py").write_text("x = 1\n", encoding="utf-8")
    assert "tests" in _next_step(engine, engine.harness.agents["verifier"])


def test_next_step_asks_the_verifier_to_review_a_failed_test(tmp_path):
    engine = _live(tmp_path)
    engine.gate_ok = True
    (engine.workdir / "src" / "demo.py").write_text("x = 1\n", encoding="utf-8")
    (engine.workdir / "tests" / "test_demo.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    _publish(engine, "verification", {"passed": False, "failed": ["test_x"]})
    step = _next_step(engine, engine.harness.agents["verifier"])
    assert "核对" in step or "重写" in step


def test_tool_blocked_after_three_refusals(tmp_path):
    engine = _live(tmp_path)
    architect = engine.harness.agents["architect"]
    engine.scratch.setdefault("architect", {})["search_count"] = 2
    choice = {"action": "tool", "tool": "knowledge.search", "args": {"query": "x"}}
    first = _validate(engine, architect, choice)
    second = _validate(engine, architect, choice)
    third = _validate(engine, architect, choice)
    assert "停用" not in first and "停用" not in second
    assert "停用" in third
    after = _validate(engine, architect, choice)
    assert "停用" in after


def test_relaxed_disables_repeat_guard_and_ownership(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    engine.relaxed = True
    agent = engine.harness.agents["architect"]
    for _ in range(3):
        assert _repeat_guard(engine, agent, "artifact.read", {"id": "spec"}) == ""
    engine.check_ownership("implementer", "spec")
