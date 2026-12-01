"""一拍只叫醒有活的角色，看板仍按固定顺序补齐空转。"""

from helix.engine import Engine
from helix.scheduler import dispatch, order


def _lanes(beat):
    return {lane["agent"]: lane for lane in beat["lanes"]}


def test_lanes_keep_order_and_fill_idle(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    state = engine.beat()
    lanes = state["beats"][-1]["lanes"]
    assert [lane["agent"] for lane in lanes] == order(engine)
    assert lanes[0]["action"] == "pin"
    assert _lanes(state["beats"][-1])["verifier"]["action"] == "idle"


def test_dispatch_only_wakes_roles_with_work(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    awake = dispatch(engine)
    assert "conductor" in awake
    assert "analyst" in awake
    assert "verifier" not in awake
    assert "implementer" not in awake


def test_paused_conductor_still_leaves_a_lane(tmp_path):
    engine = Engine.start("tab", workdir=tmp_path)
    engine.beat()
    engine.conductor_paused = True
    engine.beat()
    lane = _lanes(engine.beats[-1])["conductor"]
    assert lane["action"] == "idle"
    assert "暂停" in lane["because"]


def test_beat_records_the_letter_that_started_it(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    for _ in range(6):
        engine.beat()
        if any(beat["trigger"] for beat in engine.beats):
            break
    trigger = next(beat["trigger"] for beat in engine.beats if beat["trigger"])
    assert trigger["agent"] in order(engine)
    assert trigger["kind"]
    assert trigger["message_id"]


def test_live_still_wakes_every_role(tmp_path):
    from helix.model_client import ScriptedModel

    model = ScriptedModel([{"action": "idle", "because": "等"}] * 8)
    engine = Engine.start_live("写个 greet", workdir=tmp_path / "live", model=model, coder=None)
    engine.beat()
    assert len(model.calls) == 4
