"""外部断言：不经过模型自己的测试，按固定用例直接检查 src。"""

from __future__ import annotations

import json

from helix import evaluate
from helix.oracle import check


def _write(workdir, name: str, source: str) -> None:
    src = workdir / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / name).write_text(source, encoding="utf-8")


def test_oracle_calls_the_model_source_directly(tmp_path):
    _write(tmp_path, "anything.py", "def greet(name):\n    return '你好，' + name\n")
    result = check(
        tmp_path,
        {
            "call": "greet",
            "cases": [
                {"args": ["小明"], "returns": "你好，小明"},
                {"args": [""], "returns": "你好，"},
            ],
        },
    )
    assert result["passed"] is True
    assert result["checked"] == 2


def test_oracle_reports_the_wrong_return_value(tmp_path):
    _write(tmp_path, "greet.py", "def greet(name):\n    return 'hello, ' + name\n")
    result = check(tmp_path, {"call": "greet", "cases": [{"args": ["小明"], "returns": "你好，小明"}]})
    assert result["passed"] is False
    assert "期望" in result["failures"][0]


def test_oracle_accepts_declared_errors_and_rejects_missing_exceptions(tmp_path):
    _write(tmp_path, "split.py", "def split(total, people):\n    return [total]\n")
    result = check(
        tmp_path,
        {
            "call": "split",
            "cases": [
                {"label": "正常", "args": [9, 1], "returns": [9]},
                {"label": "人数为0应报错", "args": [9, 0], "expect_error": True},
            ],
        },
    )
    assert result["passed"] is False
    assert "应当报错" in result["failures"][0]

    _write(tmp_path, "split.py", "def split(total, people):\n    if people < 1:\n        raise ValueError('人数')\n    return [total]\n")
    result = check(
        tmp_path,
        {"call": "split", "cases": [{"args": [9, 0], "expect_error": True}]},
    )
    assert result["passed"] is True


def test_oracle_says_when_the_function_is_missing(tmp_path):
    _write(tmp_path, "solo.py", "def other():\n    return 1\n")
    result = check(tmp_path, {"call": "greet", "cases": [{"args": [], "returns": ""}]})
    assert result["passed"] is False
    assert "没有可调用的 greet" in result["reason"]


def test_evaluate_records_oracle_result(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [])

    class Stub:
        def __init__(self, workdir) -> None:
            self.status = "running"
            self.beat_no = 0
            self.model = object()
            self.workdir = workdir

        def beat(self) -> dict:
            self.beat_no += 1
            self.status = "accepted"
            return {}

        def public_state(self) -> dict:
            return {"status": self.status, "stage": "accept", "reason": ""}

    run = tmp_path / "run"
    _write(run, "greet.py", "def greet(name):\n    return '你好，' + name\n")
    (tmp_path / "01-demo.md").write_text("写 greet(name)。", encoding="utf-8")
    (tmp_path / "01-demo.json").write_text(
        json.dumps(
            {
                "oracle": {"call": "greet", "cases": [{"args": ["小明"], "returns": "你好，小明"}]},
                "expect": {"status": "accepted", "oracle": True},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub(run))
    assert rows[0]["oracle_passed"] is True
    assert rows[0]["checks"] == []
    stats = evaluate.summary(rows)
    assert stats["oracle_checked"] == 1
    assert stats["oracle_ok"] == 1
