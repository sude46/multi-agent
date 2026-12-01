"""模型连通性自检：成功与失败都给出明确结论。"""

from helix.model_client import ScriptedModel, probe


def test_probe_reports_success():
    result = probe(ScriptedModel(["OK"]))
    assert result["ok"] is True
    assert result["reply"] == "OK"


def test_probe_reports_failure():
    result = probe(ScriptedModel([]))
    assert result["ok"] is False
    assert "没有下一拍" in result["error"]
