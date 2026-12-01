"""评测驱动：重复轮次、请示预填、失败注入、期望检查和用例过滤。"""

from helix import evaluate
from helix.engine import Engine


class Stub:
    def __init__(self, finish: str = "accepted", model=object()) -> None:
        self.status = "running"
        self.beat_no = 0
        self.finish = finish
        self.model = model

    def beat(self) -> dict:
        self.beat_no += 1
        self.status = self.finish
        return {}

    def public_state(self) -> dict:
        return {"status": self.status, "stage": "accept" if self.status == "accepted" else "build", "reason": ""}


def test_evaluate_records_every_run(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [])
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=2, make_engine=lambda brief: Stub())
    assert [row["status"] for row in rows] == ["accepted", "accepted"]
    assert [row["run"] for row in rows] == [1, 2]
    assert evaluate.summary(rows)["accepted"] == 2


def test_evaluate_marks_missing_model(tmp_path):
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub(model=None))
    assert rows[0]["status"] == "no_model"


def test_evaluate_stops_when_a_question_is_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [{"question_id": "Q1"}])
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub())
    assert rows[0]["status"] == "blocked"
    assert rows[0]["beats"] == 0


def test_evaluate_can_filter_by_case(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [])
    (tmp_path / "01-a.md").write_text("甲。", encoding="utf-8")
    (tmp_path / "02-b.md").write_text("乙。", encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=1, only=["02-b"], make_engine=lambda brief: Stub())
    assert [row["case"] for row in rows] == ["02-b"]


def test_case_sidecar_answers_pending_question(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [{"question_id": "Q1"}])
    answered = []
    monkeypatch.setattr(evaluate, "answer_live", lambda engine, qid, *rest: answered.append((qid, rest)))
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    (tmp_path / "01-demo.json").write_text(
        '{"answers": {"Q1": ["保留", "保留逗号", "委托方要求"]}, "expect": {"status": "accepted"}}',
        encoding="utf-8",
    )
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub())
    assert answered == [("Q1", ("保留", "保留逗号", "委托方要求"))]
    assert rows[0]["checks"] == []


def test_wildcard_answer_handles_model_generated_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [{"question_id": "Q-model-7"}])
    answered = []
    monkeypatch.setattr(evaluate, "answer_live", lambda engine, qid, *rest: answered.append(qid))
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    (tmp_path / "01-demo.json").write_text('{"answers": {"*": ["a", "b", "c"]}}', encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub())
    assert answered == ["Q-model-7"]
    assert rows[0]["status"] == "accepted"


def test_expectation_reports_missing_clarify(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "open_questions", lambda engine: [])
    (tmp_path / "01-demo.md").write_text("写一个 hello()。", encoding="utf-8")
    (tmp_path / "01-demo.json").write_text('{"expect": {"clarify": true}}', encoding="utf-8")
    rows = evaluate.evaluate(tmp_path, runs=1, make_engine=lambda brief: Stub())
    assert rows[0]["checks"] == ["没有先请示"]
    assert evaluate.summary(rows)["checks_ok"] == 0


def test_injected_test_failure_is_returned_once(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path / "fault")
    engine.faults["test_run_failures"] = 1
    box = engine.make_box("verifier", {"id": "inject", "tools": ["test.run"]})
    result = box.run_tests("tests/test_injected.py")
    assert result["data"]["passed"] is False
    assert result["data"]["failed"] == ["test_injected_failure"]
    assert engine.faults["test_run_failures"] == 0

