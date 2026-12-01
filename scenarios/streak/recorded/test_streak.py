"""录好的测试文稿。运行时只把它写进 tests/，不根据方案再生成一份。"""

from streak import streak_points


def test_total_sum():
    """R1 总积分等于逐日相加。"""
    assert streak_points([{"weekend": False}] * 3) == 3


def test_weekend_bonus():
    """R2 周末一天记两分。"""
    assert streak_points([{"weekend": True}, {"weekend": False}]) == 3
