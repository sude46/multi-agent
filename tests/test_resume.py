"""SQLite 快照与续跑：状态能恢复，事件/工件/裁决能查。"""

import sqlite3

import pytest

from helix import persistence
from helix.engine import Engine
from helix.model_client import ScriptedModel


def test_run_db_has_state_events_and_artifacts(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    engine.beat()
    db = persistence.db_path(tmp_path)
    assert db.exists()
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] >= 1
    row = persistence.summary(db)
    assert row["id"] == engine.id
    assert row["beats"] == 1
    assert row["status"] == engine.status


def test_resume_recorded_run_continues_identically(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    engine.beat()
    resumed = Engine.resume(engine.id, workdir=tmp_path)
    assert resumed.id == engine.id
    assert resumed.beat_no == engine.beat_no
    assert resumed.status == engine.status
    assert resumed.public_state()["artifacts"] == engine.public_state()["artifacts"]
    assert resumed.public_state()["inboxes"] == engine.public_state()["inboxes"]
    assert resumed.public_state()["timeline"] == engine.public_state()["timeline"]
    left = engine.beat()
    right = resumed.beat()
    assert left["beats"] == right["beats"]
    assert left["status"] == right["status"]


def test_resume_live_run_restores_brief_and_artifacts(tmp_path):
    folder = tmp_path / "live"
    engine = Engine.start_live("写一个 demo(a)，返回 a。", workdir=folder, model=ScriptedModel([]))
    record = engine.store.publish("spec", "spec", "方案", {"policies": {}, "mappings": []})
    engine.sync_artifact(record)
    engine.save()
    resumed = Engine.resume(engine.id, workdir=folder, model=ScriptedModel([]))
    assert resumed.scenario.mode == "live"
    assert resumed.scenario.brief == engine.scenario.brief
    assert resumed.spec == {"policies": {}, "mappings": []}
    assert resumed.store.items["spec"]["rev"] == 1
    assert resumed.model is not None


def test_resume_missing_run_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        Engine.resume("missing-run", workdir=tmp_path)


def test_list_summaries_reads_run_db(tmp_path):
    workspace = tmp_path / "workspace"
    engine = Engine.start("harbor", workdir=workspace / "harbor-demo")
    rows = persistence.list_summaries(workspace)
    assert [row["id"] for row in rows] == [engine.id]
    assert rows[0]["scenario"] == "harbor"
    assert rows[0]["beats"] == 0
