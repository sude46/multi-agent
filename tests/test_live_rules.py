"""真模型路径上的硬规则：重复动作退回、下一步提示。"""

from helix.engine import Engine
from helix.live import _next_step, _repeat_guard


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


def test_relaxed_disables_repeat_guard_and_ownership(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    engine.relaxed = True
    agent = engine.harness.agents["architect"]
    for _ in range(3):
        assert _repeat_guard(engine, agent, "artifact.read", {"id": "spec"}) == ""
    engine.check_ownership("implementer", "spec")
