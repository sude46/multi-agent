"""录好的编码代理初稿。余数给了最后一人，和裁决相反。"""


def split_bill(total_cents: int, people: list[dict]) -> list[dict]:
    if not isinstance(total_cents, int) or total_cents < 0:
        raise ValueError("总额必须是非负整数分")
    if not people:
        raise ValueError("至少一个人")
    units = []
    for person in people:
        shares = person["shares"]
        halves = shares * 2
        if shares <= 0 or abs(halves - round(halves)) > 1e-9:
            raise ValueError("份数必须是正的半份整数倍")
        units.append(int(round(halves)))
    unit_sum = sum(units)
    base = total_cents // unit_sum
    remainder = total_cents - base * unit_sum
    amounts = [base * unit for unit in units]
    amounts[-1] += remainder
    return [{"name": person["name"], "cents": amount} for person, amount in zip(people, amounts)]
