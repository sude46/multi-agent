"""录好的测试文稿。运行时只把它写进 tests/，不根据方案再生成一份。"""

from split_bill import split_bill


def test_sum_matches_total():
    """R1 所有人加起来必须正好等于账单。"""
    got = split_bill(99, [{"name": "甲", "shares": 1}, {"name": "乙", "shares": 0.5}])
    assert sum(item["cents"] for item in got) == 99


def test_light_is_half_share():
    """R2 少喝的份数按半份计入。"""
    got = split_bill(
        1000,
        [
            {"name": "甲", "shares": 1},
            {"name": "乙", "shares": 0.5},
            {"name": "丙", "shares": 1},
        ],
    )
    assert [item["cents"] for item in got] == [400, 200, 400]


def test_remainder_to_first():
    """R3 剩余的分全部归名单里的第一人。"""
    got = split_bill(
        100,
        [
            {"name": "甲", "shares": 1},
            {"name": "乙", "shares": 1},
            {"name": "丙", "shares": 1},
        ],
    )
    assert [item["cents"] for item in got] == [36, 32, 32]
