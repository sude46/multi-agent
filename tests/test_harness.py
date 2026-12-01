from helix.engine import Engine


def test_architect_cannot_ask_stakeholder(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    box = engine.make_box("architect", {"id": "probe", "tools": ["stakeholder.ask"]})
    result = box.ask(["Q_tie"])
    assert result["ok"] is False
    assert "不能使用" in result["error"]


def test_draft_skill_cannot_search_knowledge(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    draft = engine.harness.agents["implementer"].match({"kind": "task", "payload": {"goal": "build"}})
    assert draft.meta["release_on_settle"] is False
    assert "knowledge.search" not in draft.tools
    box = engine.make_box("implementer", draft)
    result = box.search("成交释放")
    assert result["ok"] is False
    repair = engine.harness.agents["implementer"].match({"kind": "critique", "payload": {}})
    assert repair.meta["release_on_settle"] is True
    assert "knowledge.search" in repair.tools
    found = engine.make_box("implementer", repair).search("成交释放")
    assert found["ok"] is True
    assert "成交释放" in found["data"]["excerpt"]


def test_path_prefix_blocks_tests_directory(tmp_path):
    engine = Engine.start(workdir=tmp_path)
    draft = engine.harness.agents["implementer"].match({"kind": "task", "payload": {"goal": "build"}})
    box = engine.make_box("implementer", draft)
    denied = box.write_code("tests/hack.py", "x = 1\n", marker="draft")
    assert denied["ok"] is False
    assert "src/" in denied["error"]
    architect = engine.harness.agent("architect")
    assert architect.budget == 4200
    assert architect.fetch_cap == 1600
    assert "stakeholder.ask" not in architect.tool_names
