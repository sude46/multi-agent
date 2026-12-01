"""工件归属：角色只能发布自己声明产出的工件。"""

import pytest

from helix.engine import Engine
from helix.protocol import ProtocolError


def _box(engine, agent_id):
    return engine.make_box(agent_id, {"id": "probe", "tools": ["artifact.publish", "artifact.patch"]})


def test_implementer_cannot_publish_spec(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    with pytest.raises(ProtocolError):
        _box(engine, "implementer").publish("spec", "spec", "越权方案", {"policies": {}, "mappings": []})


def test_implementer_can_publish_code(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    record = _box(engine, "implementer").publish("code", "code", "初稿", {"files": []})
    assert record["ok"] is True


def test_analyst_cannot_publish_adr(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    body = {"title": "越权", "decision_ids": [], "citation": "x", "rejected": []}
    with pytest.raises(ProtocolError):
        _box(engine, "analyst").publish("adr", "adr", "越权", body)
