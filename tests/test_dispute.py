"""冲突与仲裁：同一组失败触发仲裁，裁决后任务回到负责人并验收。"""

from helix import arbiter
from helix.engine import Engine


def _run_until_dispute(engine, limit: int = 16):
    while engine.status not in ("accepted", "failed") and engine.beat_no < limit:
        engine.beat()
        opened = next(iter(arbiter.open_items(engine)), None)
        if opened:
            return opened
    return None


def test_dispute_resolves_and_finishes(tmp_path):
    engine = Engine.start("dispute", workdir=tmp_path)
    opened = _run_until_dispute(engine)
    assert opened is not None
    assert opened["kind"] == "critique_loop"
    assert set(opened["parties"]) == {"verifier", "implementer"}
    assert opened["owner"] == "implementer"

    arbiter.resolve(engine, opened["id"], "按测试口径修复", "以验收测试为准", "测试是验收标准")
    assert engine.decisions[-1]["id"] == f"A-{opened['id']}"

    while engine.status not in ("accepted", "failed") and engine.beat_no < 16:
        engine.beat()
    assert engine.status == "accepted"
    assert engine.store.items["verification"]["body"]["passed"] is True
    assert engine.decisions[-1]["label"] == "以验收测试为准"
