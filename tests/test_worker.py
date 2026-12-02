"""单进程队列：排队、串行推进、每 run 锁和重启恢复。"""

from helix.engine import Engine
from helix.persistence import list_summaries
from helix.worker import RunQueue


def test_queue_runs_recorded_scene_to_terminal(tmp_path):
    queue = RunQueue()
    engine = Engine.start("harbor", workdir=tmp_path)
    assert queue.submit(engine) is True
    assert engine.status == "queued"
    assert queue.wait_idle(60) is True
    assert engine.status in ("accepted", "failed")
    assert engine.beat_no > 0
    assert queue.submit(engine) is False


def test_run_lock_blocks_second_submit(tmp_path):
    queue = RunQueue()
    engine = Engine.start("harbor", workdir=tmp_path)
    lock = queue.lock_for(engine.id)
    lock.acquire()
    try:
        assert queue.submit(engine) is False
    finally:
        lock.release()


def test_recover_requeues_queued_run(tmp_path):
    workspace = tmp_path / "workspace"
    engine = Engine.start("harbor", workdir=workspace / "harbor-recover")
    engine.status = "queued"
    engine.save()
    assert list_summaries(workspace)[0]["status"] == "queued"

    queue = RunQueue()
    recovered = queue.recover(workspace)
    assert [item.id for item in recovered] == [engine.id]
    assert queue.wait_idle(60) is True
    assert recovered[0].status in ("accepted", "failed")
