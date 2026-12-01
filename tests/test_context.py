from helix.context import AUTO_SLICE_MAX, Budget, build_pack, marks


def _pack(**kwargs):
    base = dict(
        budget=4200,
        fetch_cap=1600,
        mission="港记使命",
        pins=[{"key": "discipline", "text": "不可逆口径未裁决前，不得假设。"}],
        decisions=[],
        requirement_index=[{"id": "R1", "title": "登记", "status": "confirmed", "blocks": []}],
        questions=[],
        artifacts=[],
        transcript=[],
        refs=[],
    )
    base.update(kwargs)
    return build_pack(**base)


def test_decisions_survive_a_tiny_budget():
    decisions = [
        {
            "id": "D_tie",
            "topic": "tie_break",
            "choice": "price_desc_then_earlier",
            "label": "价高者得，同价则先出价者得",
            "rationale": "更早的出价是先作出的承诺，不能被后手挤掉。",
        }
    ]
    pack = _pack(budget=30, fetch_cap=10, decisions=decisions)
    assert pack["forced_overrun"] is True
    assert pack["decisions"][0]["id"] == "D_tie"
    assert pack["decisions"][0]["choice"] == "price_desc_then_earlier"


def test_large_slice_is_not_auto_included():
    glossary = "北港渔协档案用语。" + "冰鲜只是档案词。" * 80
    requirements = "验收正文必须写清楚。" * 40
    assert marks(glossary) > AUTO_SLICE_MAX
    assert marks(requirements) > AUTO_SLICE_MAX
    pack = _pack(
        artifacts=[
            {
                "id": "prd",
                "slices": {
                    "summary": "已确认 6 条，待裁决 6 条。",
                    "glossary": glossary,
                    "requirements": requirements,
                },
            }
        ]
    )
    sections = {item["name"]: item for item in pack["sections"]}
    assert sections["prd·summary"]["included"] is True
    assert sections["prd·glossary"]["included"] is False
    assert "自动装入" in sections["prd·glossary"]["reason"]
    assert sections["prd·requirements"]["included"] is False
    blob = str(pack)
    assert "北港渔协档案用语" not in blob
    assert "冰鲜只是档案词" not in blob


def test_glossary_over_fetch_cap_is_refused():
    glossary = "北港渔协档案用语。" + "泊位档案。" * 400
    cost = marks(glossary)
    assert cost > 1600
    ok, reason = Budget(4200, 800, 1600).try_read(cost)
    assert ok is False
    assert "上限" in reason


def test_requirement_slice_under_cap_can_be_read():
    body = "登记时按重量预占。" * 20
    assert marks(body) < 1600
    budget = Budget(4200, 800, 1600)
    ok, reason = budget.try_read(marks(body))
    assert ok is True
    assert reason == ""
