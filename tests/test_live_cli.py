"""新委托的命令行驱动：答复、拍数上限和参数解析都可以离线验。"""

import pytest

from helix import __main__ as cli


class StubEngine:
    def __init__(self, finish: str = "accepted") -> None:
        self.status = "running"
        self.beat_no = 0
        self.beats = []
        self.saved = 0
        self.finish = finish

    def beat(self) -> dict:
        self.beat_no += 1
        self.beats.append({"beat": self.beat_no, "trigger": None, "lanes": []})
        self.status = self.finish
        return {"stepped": True, "beat": self.beat_no, "beats": self.beats, "agents": [], "status": self.status}

    def public_state(self) -> dict:
        return {"status": self.status, "stage": "accept", "beats": self.beats, "agents": [], "timeline": []}

    def save(self) -> None:
        self.saved += 1


def _pending():
    return [
        {
            "question_id": "Q1",
            "prompt": "问候里要不要保留中文逗号",
            "intent": "请示",
            "from": "architect",
            "to": "analyst",
            "topic": "punctuation",
            "message_id": "m-1",
        }
    ]


def test_parse_answers():
    parsed = cli._parse_answers(["Q1=保留|保留中文逗号|委托方要求"])
    assert parsed == {"Q1": ("保留", "保留中文逗号", "委托方要求")}
    with pytest.raises(ValueError):
        cli._parse_answers(["Q1=只给选择"])


def test_ask_answer_reads_three_lines():
    lines = iter(["保留", "保留中文逗号", "委托方要求"])
    choice, label, rationale = cli._ask_answer({"question_id": "Q1", "prompt": "逗号"}, ask=lambda _prompt: next(lines))
    assert (choice, label, rationale) == ("保留", "保留中文逗号", "委托方要求")


def test_drive_answers_pending_question_before_the_beat(monkeypatch):
    asked = []
    monkeypatch.setattr(cli, "open_questions", lambda engine: _pending())
    monkeypatch.setattr(
        cli,
        "answer_live",
        lambda engine, qid, choice, label, rationale: asked.append((qid, choice, label, rationale)),
    )
    state = cli._drive(StubEngine(), {"Q1": ("保留", "保留中文逗号", "委托方要求")}, max_beats=4)
    assert state["status"] == "accepted"
    assert asked == [("Q1", "保留", "保留中文逗号", "委托方要求")]


def test_drive_fails_when_max_beats_is_reached(monkeypatch):
    monkeypatch.setattr(cli, "open_questions", lambda engine: [])
    engine = StubEngine(finish="running")
    state = cli._drive(engine, {}, max_beats=3)
    assert state["status"] == "failed"
    assert "超过最大节拍" in engine.reason
    assert engine.saved == 1
