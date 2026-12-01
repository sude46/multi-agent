from helix.protocol import ProtocolError, validate_message


def _base(**overrides):
    message = {
        "v": "a2a/1",
        "id": "m001",
        "run": "harbor-test",
        "turn": 1,
        "from": "conductor",
        "to": "analyst",
        "kind": "task",
        "intent": "澄清",
        "caused_by": "m000",
        "refs": [],
        "expects": None,
        "payload": {"goal": "elicit"},
    }
    message.update(overrides)
    return message


def test_valid_task_has_no_errors():
    assert validate_message(_base()) == []


def test_clarify_reply_requires_decision_ids():
    errors = validate_message(
        _base(kind="clarify_reply", frm="analyst", to="architect", payload={})
    )
    assert any("裁决" in item for item in errors)


def test_critique_requires_failures():
    errors = validate_message(
        _base(kind="critique", payload={"summary": "未通过", "failures": []})
    )
    assert any("失败" in item for item in errors)


def test_notice_must_broadcast():
    errors = validate_message(_base(kind="notice", to="analyst", payload={"text": "侧记"}))
    assert errors


def test_self_task_needs_bootstrap():
    errors = validate_message(_base(to="conductor", payload={"goal": "start"}))
    assert errors


def test_bootstrap_self_task_is_allowed():
    assert validate_message(_base(to="conductor", payload={"goal": "start", "bootstrap": True}, caused_by=None)) == []


def test_initiative_uses_a_decision_id():
    message = _base(
        kind="clarify",
        to="analyst",
        caused_by="dec-architect-004",
        payload={"question_ids": ["Q_tie"], "initiative": True},
    )
    assert validate_message(message) == []
    missing = _base(
        kind="clarify",
        to="analyst",
        caused_by=None,
        payload={"question_ids": ["Q_tie"], "initiative": True},
    )
    assert any("决定编号" in item or "因果" in item for item in validate_message(missing))


def test_protocol_error_is_an_exception():
    assert issubclass(ProtocolError, Exception)
