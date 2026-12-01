"""LangGraph 适配层回归：图跑法与内核跑法必须得到同一场结果。"""

from helix.engine import Engine
from helix.framework.langgraph_runner import describe_graph, run_scenario


def _lanes(state: dict) -> list:
    return [[(lane["agent"], lane["action"]) for lane in beat["lanes"]] for beat in state["beats"]]


def test_harbor_runs_to_accepted_on_graph(tmp_path):
    result = run_scenario("harbor", workdir=tmp_path)
    assert result["state"]["status"] == "accepted"
    assert result["engine"].status == "accepted"
    assert any((tmp_path / "src").glob("*.py"))


def test_graph_and_engine_produce_same_beats(tmp_path):
    direct = Engine.start("harbor", workdir=tmp_path / "direct", clean=True).play()
    graph = run_scenario("harbor", workdir=tmp_path / "graph")
    assert _lanes(graph["engine"].public_state()) == _lanes(direct)


def test_every_agent_is_a_node(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    drawing = describe_graph(engine)
    for agent_id in engine.harness.agents:
        assert f"agent_{agent_id}" in drawing
    assert "open_beat" in drawing
    assert "close_beat" in drawing


def test_streak_scenario_runs_on_graph(tmp_path):
    result = run_scenario("streak", workdir=tmp_path)
    assert result["state"]["status"] == "accepted", result["state"].get("reason")
