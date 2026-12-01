"""拓扑不变量：任意参与者互发合法信、因果可追、越权与广播仍受协议约束。"""

from __future__ import annotations

import pytest

from helix.engine import Engine
from helix.protocol import ProtocolError
from helix.scheduler import dispatch


def _send(engine, frm, to, kind="task", payload=None, caused_by="seed", intent="probe"):
    return engine.new_message(
        frm=frm,
        to=to,
        kind=kind,
        intent=intent,
        payload=payload if payload is not None else {"goal": "试探"},
        caused_by=caused_by,
        refs=[],
        expects=None,
        bootstrap=False,
    )


def test_any_two_participants_can_message_each_other(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    for frm, to in [("verifier", "analyst"), ("analyst", "verifier"), ("conductor", "implementer")]:
        message = _send(engine, frm, to)
        engine.bus.deliver(message)
        assert message["id"] in engine.bus.pending_ids(to)
        assert message["id"] not in engine.bus.pending_ids(frm)

    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "ghost")
    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "*")


def test_causal_chain_follows_caused_by(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    first = _send(engine, "verifier", "analyst")
    second = engine.new_message(
        frm="analyst",
        to="implementer",
        kind="task",
        intent="follow",
        payload={"goal": "跟进"},
        caused_by=first["id"],
        refs=[first["id"]],
        expects=None,
        bootstrap=False,
    )
    timeline = [{"message": first}, {"message": second}]
    assert engine.bus.causal(timeline, second["id"]) == [first["id"], second["id"]]
    assert engine.bus.causal(timeline, first["id"]) == [first["id"]]


def test_protocol_rejects_invalid_envelopes(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "analyst", kind="handoff", payload={"goal": "没有工件"})
    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "verifier")
    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "analyst", caused_by=None)
    with pytest.raises(ProtocolError):
        _send(engine, "verifier", "analyst", payload={"goal": "x", "initiative": True}, caused_by=None)


def test_notices_stay_out_of_every_inbox(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    notice = engine.new_message(
        frm="verifier",
        to="*",
        kind="notice",
        intent="侧记",
        payload={"text": "只进时间线"},
        caused_by="seed",
        refs=[],
        expects=None,
        bootstrap=False,
    )
    engine.bus.deliver(notice)
    for agent_id in engine.bus.boxes:
        assert notice["id"] not in engine.bus.pending_ids(agent_id)


def test_topology_does_not_widen_tool_grants(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    incoming = _send(engine, "analyst", "verifier")
    engine.bus.deliver(incoming)

    outsider = engine.make_box("analyst", {"id": "probe", "tools": ["code.write"]})
    denied = outsider.write_code("src/x.py", "x = 1\n")
    assert denied["ok"] is False
    assert "不能使用" in denied["error"]

    verifier = engine.make_box("verifier", {"id": "probe", "tools": ["code.write"]})
    outside_prefix = verifier.write_code("src/verifier.py", "x = 1\n")
    assert outside_prefix["ok"] is False
    assert "tests/" in outside_prefix["error"]

    scoped = engine.make_box("implementer", {"id": "probe", "tools": []})
    assert scoped.write_code("src/x.py", "x = 1\n")["ok"] is False


def test_routing_and_conflict_owners_come_from_declarations(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    participants = engine.participants
    assert "implementer" in participants.tool_holders("code.write")
    assert "analyst" not in participants.tool_holders("code.write")
    assert {"verifier", "implementer"} <= set(participants.consumers_of("spec"))
    assert "implementer" in participants.producers_of("code")


def test_pausing_any_participant_leaves_a_paused_lane(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    assert "analyst" in dispatch(engine)
    engine.pause("analyst")
    assert "analyst" in dispatch(engine)
    state = engine.beat()
    lane = next(
        lane
        for beat in state["beats"]
        for lane in beat["lanes"]
        if lane["agent"] == "analyst"
    )
    assert lane["action"] == "idle"
    assert "已暂停" in lane["because"]
    engine.pause("analyst", False)
    assert "analyst" in dispatch(engine)
    with pytest.raises(KeyError):
        engine.pause("ghost")
