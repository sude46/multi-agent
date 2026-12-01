"""运行快照：每拍落盘，进程退出后还能从 run.json 查。"""

import json

from helix.engine import Engine


def _saved(workdir) -> dict:
    return json.loads((workdir / "run.json").read_text(encoding="utf-8"))


def test_ready_run_is_saved_on_start(tmp_path):
    Engine.start("harbor", workdir=tmp_path)
    payload = _saved(tmp_path)
    assert payload["saved_at"]
    assert payload["state"]["status"] == "ready"
    assert payload["state"]["beats"] == []


def test_snapshot_follows_each_beat_to_acceptance(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    engine.beat()
    assert len(_saved(tmp_path)["state"]["beats"]) == 1
    state = engine.play()
    payload = _saved(tmp_path)
    assert payload["state"]["status"] == "accepted"
    assert len(payload["state"]["beats"]) == len(state["beats"])


def test_runs_lists_saved_runs(tmp_path, monkeypatch, capsys):
    from helix import __main__ as cli

    Engine.start("harbor", workdir=tmp_path / "workspace" / "harbor-demo")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    assert cli.list_runs() == 0
    out = capsys.readouterr().out
    assert "harbor-demo" in out
    assert "ready" in out
