"""模型连通性自检：成功与失败都给出明确结论。"""

from helix.model_client import ScriptedModel, _read_dotenv, probe


def test_dotenv_parser_reads_quotes_and_ignores_comments(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        '# 注释\nHELIX_MODEL_BASE_URL="https://example/v1"\n\nHELIX_MODEL_NAME= m \n',
        encoding="utf-8",
    )
    env = _read_dotenv(path)
    assert env["HELIX_MODEL_BASE_URL"] == "https://example/v1"
    assert env["HELIX_MODEL_NAME"] == "m"


def test_probe_reports_success():
    result = probe(ScriptedModel(["OK"]))
    assert result["ok"] is True
    assert result["reply"] == "OK"


def test_probe_reports_failure():
    result = probe(ScriptedModel([]))
    assert result["ok"] is False
    assert "没有下一拍" in result["error"]
