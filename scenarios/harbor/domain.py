"""港记账本：领域模型、内核源码和验收测试都从裁决长出来。

这是场景自带的业务插件，内核不 import 它；由 helix/scenario.py 在装载港记时按路径加载。
"""

from __future__ import annotations

from helix.scenario import ScenarioError

MAPPINGS = [
    {"req": "R1", "component": "Ledger.register", "test": "test_register"},
    {"req": "R2", "component": "Ledger.register", "test": "test_capacity_reject"},
    {"req": "R3", "component": "Ledger.withdraw", "test": "test_withdraw_releases"},
    {"req": "R4", "component": "Ledger.settle", "test": "test_unsold_keeps_capacity"},
    {"req": "R5", "component": "Ledger.settle", "test": "test_sale_releases_capacity"},
    {"req": "R6", "component": "Ledger.bid", "test": "test_late_bid"},
    {"req": "R7", "component": "Ledger.settle", "test": "test_single_winner_whole_lot"},
    {"req": "R8", "component": "Ledger.settle", "test": "test_higher_price_wins"},
    {"req": "R9", "component": "Ledger.settle", "test": "test_earlier_tie_wins"},
    {"req": "R10", "component": "Ledger.bid", "test": "test_replace_bid"},
    {"req": "R11", "component": "Ledger.settle", "test": "test_reasons_present"},
    {"req": "R12", "component": "Ledger.settle", "test": "test_no_double_settle"},
]

REASON_CODES = [
    "OK_REGISTER",
    "BAD_INPUT",
    "CAPACITY",
    "OK_WITHDRAW",
    "NOT_FOUND",
    "LOT_CLOSED",
    "WINDOW_OPEN",
    "NO_WINDOW",
    "OK_BID",
    "LATE",
    "WIN",
    "UNSOLD",
    "ALREADY_SETTLED",
    "OUTBID",
    "OUTBID_TIME",
]

SUPPORTED = {
    "tie_break": "price_desc_then_earlier",
    "lot_split": "atomic",
    "capacity_timing": "reserve_on_register",
    "bid_revise": "replace_previous",
}


class DomainError(ScenarioError):
    pass


def glossary() -> str:
    lines = [
        "北港渔协档案用语。这些条目只帮助辨认渔获和泊位，不是结算、库容或成交政策。",
    ]
    words = ["带鱼", "黄鱼", "墨鱼", "鲅鱼", "鲳鱼", "海带", "紫菜", "冰鲜", "转栈", "磅秤", "船籍", "泊位", "潮位", "网具", "舱温", "盐度"]
    notes = [
        "常见于近海鲜销，过磅后按批次入库。",
        "档案里只记名称，不决定买方和价格。",
        "冷库台账用它做检索，不表示已经成交。",
        "船籍登记使用，和窗口截止无关。",
    ]
    for index in range(100):
        lines.append(f"{index + 1:02d}. {words[index % len(words)]}：{notes[index % len(notes)]} 条目 {index + 1}。")
    return "\n".join(lines)


def build_spec(
    requirements: list[dict],
    decisions: list[dict],
    capacity_text: str,
    explain_text: str,
    capacity_kg: int,
) -> tuple[dict, dict]:
    if any(item.get("status") != "confirmed" for item in requirements):
        raise DomainError("仍有未确认需求，不能冻结领域模型")
    by_topic = {item["topic"]: item for item in decisions}
    for topic, choice in SUPPORTED.items():
        if topic not in by_topic:
            raise DomainError(f"缺少裁决 {topic}")
        if by_topic[topic]["choice"] != choice:
            raise DomainError(f"当前场景构建器不能实现 {topic}={by_topic[topic]['choice']}")
    if "登记时预占" not in capacity_text:
        raise DomainError("方案未引用库容知识")
    if "成交时才占用" not in capacity_text:
        raise DomainError("方案没有对照被放弃的库容做法")
    if "原因码" not in explain_text:
        raise DomainError("方案未引用可解释性知识")
    policies = {
        topic: {
            "topic": topic,
            "decision_id": item["id"],
            "choice": item["choice"],
            "label": item["label"],
        }
        for topic, item in by_topic.items()
    }
    spec = {
        "name": "HarborLedger",
        "capacity_kg": capacity_kg,
        "time_unit": "整数时间，越大越晚。960 表示 16:00。迟到在出价当时拒绝。",
        "policies": policies,
        "invariants": [
            {"id": "I1", "text": "已占用重量不超过冷库容量", "reqs": ["R2"]},
            {"id": "I2", "text": "每批至多一名买方，且拿走全部重量", "reqs": ["R7"]},
            {"id": "I3", "text": "成交、流拍、撤批之后不再接受出价", "reqs": ["R3", "R12"]},
            {"id": "I4", "text": "价高者得；同价更早者得；改价改用新时间", "reqs": ["R8", "R9", "R10"]},
            {"id": "I5", "text": "登记预占，撤批释放，成交释放，流拍不释放", "reqs": ["R2", "R3", "R4", "R5"]},
        ],
        "mappings": [dict(item) for item in MAPPINGS],
        "knowledge_ids": ["capacity-patterns", "explainability"],
        "reason_codes": list(REASON_CODES),
    }
    adr = {
        "title": "冷库采用登记时预占",
        "context": "流拍继续占用已由委托写明。成交是否释放、超容何时判定，以裁决为准。",
        "decision_ids": [item["id"] for item in decisions],
        "chosen": "reserve_on_register",
        "rejected": [
            {
                "pattern": "成交时才占用",
                "because": "若等到成交才占库，流拍批次就无法继续占用，超容也失去判定时点。",
            }
        ],
        "citation": "capacity-patterns",
        "knowledge_ids": ["capacity-patterns", "explainability"],
        "consequences": "登记、撤批、成交、流拍都要看到库容变化。同价又同时，按买方名称排序。",
    }
    return spec, adr


def render_ledger(spec: dict, *, release_on_settle: bool, skill_id: str) -> str:
    for topic, choice in SUPPORTED.items():
        if spec["policies"][topic]["choice"] != choice:
            raise DomainError(f"内核不能表达 {topic}")
    header = [
        "# 港记账本内核",
        f"# 技能: {skill_id}",
        f"# release_on_settle: {str(release_on_settle).lower()}",
    ]
    for topic, policy in spec["policies"].items():
        header.append(f"# {policy['decision_id']} {topic} = {policy['choice']} {policy['label']}")
    if release_on_settle:
        block = '        self.used_kg -= lot["kg"]\n'
    else:
        block = "        # 初稿遗漏：成交释放不在本技能的实现范围内。\n"
    return "\n".join(header) + "\n" + LEDGER.replace("__RELEASE_BLOCK__\n", block)


def render_tests(spec: dict, requirements: list[dict]) -> str:
    for topic, choice in SUPPORTED.items():
        if spec["policies"][topic]["choice"] != choice:
            raise DomainError("测试构建器还不能表达这种政策")
    if any(item.get("status") != "confirmed" for item in requirements):
        raise DomainError("还有未确认需求，不能写验收测试")
    lines = ["# 港记验收测试，由测试工程师按需求映射生成", "from ledger import Ledger", ""]
    for policy in spec["policies"].values():
        lines.append(f"# {policy['decision_id']}: {policy['choice']}")
    lines.append("")
    lines.append(TEST_BODY.strip())
    lines.append("")
    return "\n".join(lines)


LEDGER = '''from __future__ import annotations


class Ledger:
    """渔获批次、冷库占用和窗口结算。"""

    def __init__(self, capacity_kg: int) -> None:
        if not isinstance(capacity_kg, int) or capacity_kg <= 0:
            raise ValueError("容量必须是正整数")
        self.capacity_kg = capacity_kg
        self.used_kg = 0
        self.close_at: int | None = None
        self._seq = 0
        self._lots: dict[str, dict] = {}

    def _guard(self) -> None:
        if self.used_kg < 0 or self.used_kg > self.capacity_kg:
            raise RuntimeError(f"库容不变量被破坏 used={self.used_kg} cap={self.capacity_kg}")

    def _out(self, ok: bool, reason: str, detail: str, **data: object) -> dict:
        return {"ok": ok, "reason": reason, "detail": detail, "data": data}

    def _public(self, lot: dict) -> dict:
        return {key: lot[key] for key in ("id", "boat", "species", "kg", "caught_at", "status")}

    def register(self, boat: str, species: str, kg: int, caught_at: str) -> dict:
        if not boat or not species or not caught_at or not isinstance(kg, int) or kg <= 0:
            return self._out(False, "BAD_INPUT", "船号、品种、重量与捕获时间必须有效", used_kg=self.used_kg)
        if self.used_kg + kg > self.capacity_kg:
            remain = self.capacity_kg - self.used_kg
            return self._out(False, "CAPACITY", f"冷库剩余 {remain} kg，无法接纳 {kg} kg", used_kg=self.used_kg)
        self._seq += 1
        lot_id = f"L{self._seq:03d}"
        lot = {
            "id": lot_id,
            "boat": boat,
            "species": species,
            "kg": kg,
            "caught_at": caught_at,
            "status": "registered",
            "bids": {},
            "winner": None,
        }
        self._lots[lot_id] = lot
        self.used_kg += kg
        self._guard()
        return self._out(True, "OK_REGISTER", "批次已登记，并按重量预占冷库", lot_id=lot_id, lot=self._public(lot), used_kg=self.used_kg)

    def withdraw(self, lot_id: str) -> dict:
        lot = self._lots.get(lot_id)
        if lot is None:
            return self._out(False, "NOT_FOUND", "没有这个批次", used_kg=self.used_kg)
        if lot["status"] != "registered":
            return self._out(False, "LOT_CLOSED", "只有在库批次可以撤批", status=lot["status"], used_kg=self.used_kg)
        lot["status"] = "withdrawn"
        self.used_kg -= lot["kg"]
        self._guard()
        return self._out(True, "OK_WITHDRAW", "撤批已释放库容", lot_id=lot_id, used_kg=self.used_kg)

    def open_window(self, close_at: int) -> dict:
        if not isinstance(close_at, int):
            return self._out(False, "BAD_INPUT", "截止时间必须是整数", used_kg=self.used_kg)
        self.close_at = close_at
        return self._out(True, "WINDOW_OPEN", "结算窗口已开启", close_at=close_at, used_kg=self.used_kg)

    def bid(self, lot_id: str, buyer: str, price_cents: int, at: int) -> dict:
        if self.close_at is None:
            return self._out(False, "NO_WINDOW", "尚未开启结算窗口", used_kg=self.used_kg)
        lot = self._lots.get(lot_id)
        if lot is None:
            return self._out(False, "NOT_FOUND", "没有这个批次", used_kg=self.used_kg)
        if lot["status"] != "registered":
            return self._out(False, "LOT_CLOSED", "该批次已不接受出价", status=lot["status"], used_kg=self.used_kg)
        if not buyer or not isinstance(price_cents, int) or price_cents <= 0 or not isinstance(at, int):
            return self._out(False, "BAD_INPUT", "买方、价格与时间必须有效", used_kg=self.used_kg)
        if at > self.close_at:
            return self._out(False, "LATE", "出价晚于截止时间", close_at=self.close_at, used_kg=self.used_kg)
        replaced = buyer in lot["bids"]
        lot["bids"][buyer] = {"buyer": buyer, "price_cents": price_cents, "at": at}
        detail = "新出价已替换该买方的上一笔" if replaced else "出价已入账"
        return self._out(True, "OK_BID", detail, lot_id=lot_id, replaced=replaced, used_kg=self.used_kg)

    def settle(self, lot_id: str) -> dict:
        lot = self._lots.get(lot_id)
        if lot is None:
            return self._out(False, "NOT_FOUND", "没有这个批次", used_kg=self.used_kg)
        if lot["status"] == "withdrawn":
            return self._out(False, "LOT_CLOSED", "撤批后不能结算", status=lot["status"], used_kg=self.used_kg)
        if lot["status"] in ("settled", "unsold"):
            return self._out(False, "ALREADY_SETTLED", "该批次已经结束，不能再次结算", winner=lot["winner"], used_kg=self.used_kg)
        if self.close_at is None:
            return self._out(False, "NO_WINDOW", "尚未开启结算窗口", used_kg=self.used_kg)
        bids = list(lot["bids"].values())
        if not bids:
            lot["status"] = "unsold"
            return self._out(True, "UNSOLD", "截止前无人出价，批次继续占用冷库", lot_id=lot_id, used_kg=self.used_kg)
        ranked = sorted(bids, key=lambda item: (-item["price_cents"], item["at"], item["buyer"]))
        winner = ranked[0]
        losses = []
        for item in ranked[1:]:
            if item["price_cents"] < winner["price_cents"]:
                why, text = "OUTBID", "价格低于胜出买方"
            else:
                why, text = "OUTBID_TIME", "价格相同，但出价更晚"
            losses.append({"buyer": item["buyer"], "reason": why, "detail": text, "price_cents": item["price_cents"], "at": item["at"]})
        lot["status"] = "settled"
        lot["winner"] = winner["buyer"]
__RELEASE_BLOCK__
        self._guard()
        return self._out(True, "WIN", f"整批 {lot['kg']} kg 交给 {winner['buyer']}", lot_id=lot_id, winner=winner["buyer"], price_cents=winner["price_cents"], at=winner["at"], kg=lot["kg"], losses=losses, used_kg=self.used_kg)
'''

TEST_BODY = '''
def test_register():
    # R1 字段齐全且重量为正才接受，并返回批次号。
    ledger = Ledger(1000)
    bad = ledger.register("", "带鱼", 10, "05:00")
    assert bad["reason"] == "BAD_INPUT"
    assert bad["data"]["used_kg"] == 0
    assert ledger.register("海燕", "带鱼", 0, "05:00")["reason"] == "BAD_INPUT"
    ok = ledger.register("海燕", "带鱼", 120, "05:00")
    assert ok["ok"] is True
    assert ok["reason"] == "OK_REGISTER"
    assert ok["data"]["lot_id"] == "L001"
    assert ok["data"]["lot"]["boat"] == "海燕"
    assert ok["data"]["lot"]["species"] == "带鱼"
    assert ok["data"]["lot"]["kg"] == 120
    assert ok["data"]["used_kg"] == 120


def test_capacity_reject():
    # R2 登记时预占，超出容量则拒绝且不产生批次。
    full = Ledger(1000)
    assert full.register("海燕", "带鱼", 1000, "05:00")["ok"]
    over = full.register("海鸥", "黄鱼", 1, "05:01")
    assert over["ok"] is False
    assert over["reason"] == "CAPACITY"
    assert "lot_id" not in over["data"]
    assert over["data"]["used_kg"] == 1000
    ledger = Ledger(1000)
    assert ledger.register("海燕", "带鱼", 600, "05:00")["ok"]
    denied = ledger.register("海鸥", "黄鱼", 500, "05:10")
    assert denied["reason"] == "CAPACITY"
    assert denied["data"]["used_kg"] == 600


def test_withdraw_releases():
    # R3 成交前撤批，占用按重量释放。
    ledger = Ledger(1000)
    first = ledger.register("海燕", "带鱼", 600, "05:00")
    assert ledger.register("海鸥", "黄鱼", 500, "05:10")["reason"] == "CAPACITY"
    gone = ledger.withdraw(first["data"]["lot_id"])
    assert gone["reason"] == "OK_WITHDRAW"
    assert gone["data"]["used_kg"] == 0
    nxt = ledger.register("海鸥", "黄鱼", 500, "05:20")
    assert nxt["ok"] is True
    assert nxt["data"]["used_kg"] == 500
    ledger.open_window(960)
    denied = ledger.bid(first["data"]["lot_id"], "甲", 10, 1)
    assert denied["reason"] == "LOT_CLOSED"


def test_unsold_keeps_capacity():
    # R4 无人出价则继续占用。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 400, "05:00")
    done = ledger.settle(first["data"]["lot_id"])
    assert done["reason"] == "UNSOLD"
    assert done["data"]["used_kg"] == 400
    assert ledger.register("海鸥", "黄鱼", 700, "06:00")["reason"] == "CAPACITY"
    assert ledger.used_kg == 400


def test_sale_releases_capacity():
    # R5 成交后按批次重量释放，腾出的库容可以接纳新批次。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 400, "05:10")
    assert ledger.bid(first["data"]["lot_id"], "甲", 5000, 10)["ok"]
    done = ledger.settle(first["data"]["lot_id"])
    assert done["reason"] == "WIN"
    assert done["data"]["used_kg"] == 0
    nxt = ledger.register("海鸥", "黄鱼", 700, "06:00")
    assert nxt["ok"] is True


def test_late_bid():
    # R6 晚于截止的出价拒绝，不进入比价。截止时刻本身仍有效。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 100, "05:00")
    lot_id = first["data"]["lot_id"]
    assert ledger.bid(lot_id, "甲", 100, 960)["ok"]
    late = ledger.bid(lot_id, "乙", 9999, 961)
    assert late["reason"] == "LATE"
    done = ledger.settle(lot_id)
    assert done["data"]["winner"] == "甲"
    assert done["data"]["losses"] == []


def test_single_winner_whole_lot():
    # R7 恰好一名买方获得全部重量。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 400, "05:00")
    lot_id = first["data"]["lot_id"]
    ledger.bid(lot_id, "甲", 100, 1)
    ledger.bid(lot_id, "乙", 90, 2)
    done = ledger.settle(lot_id)
    assert done["reason"] == "WIN"
    assert done["data"]["winner"] == "甲"
    assert done["data"]["kg"] == 400
    assert len(done["data"]["losses"]) == 1
    assert done["data"]["losses"][0]["buyer"] == "乙"


def test_higher_price_wins():
    # R8 有效出价里价格更高者胜出。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 200, "05:00")
    lot_id = first["data"]["lot_id"]
    ledger.bid(lot_id, "乙", 100, 1)
    ledger.bid(lot_id, "甲", 200, 5)
    done = ledger.settle(lot_id)
    assert done["data"]["winner"] == "甲"
    assert done["data"]["losses"][0]["reason"] == "OUTBID"


def test_earlier_tie_wins():
    # R9 价格相同则时间更早者胜出。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 200, "05:00")
    lot_id = first["data"]["lot_id"]
    ledger.bid(lot_id, "甲", 100, 5)
    ledger.bid(lot_id, "乙", 100, 3)
    done = ledger.settle(lot_id)
    assert done["data"]["winner"] == "乙"
    assert done["data"]["losses"][0]["buyer"] == "甲"
    assert done["data"]["losses"][0]["reason"] == "OUTBID_TIME"


def test_replace_bid():
    # R10 同一买方只保留最后一笔出价及其时间。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 200, "05:00")
    lot_id = first["data"]["lot_id"]
    assert ledger.bid(lot_id, "甲", 100, 1)["data"]["replaced"] is False
    second = ledger.bid(lot_id, "甲", 50, 4)
    assert second["data"]["replaced"] is True
    ledger.bid(lot_id, "乙", 80, 3)
    done = ledger.settle(lot_id)
    assert done["data"]["winner"] == "乙"
    assert done["data"]["price_cents"] == 80


def test_reasons_present():
    # R11 每个结果都有原因码和说明。
    ledger = Ledger(1000)
    samples = [ledger.register("", "带鱼", 1, "t")]
    ok = ledger.register("海燕", "带鱼", 100, "t")
    samples.append(ok)
    samples.append(ledger.bid(ok["data"]["lot_id"], "甲", 10, 1))
    ledger.open_window(960)
    samples.append(ledger.bid(ok["data"]["lot_id"], "甲", 10, 1000))
    samples.append(ledger.settle(ok["data"]["lot_id"]))
    for sample in samples:
        assert isinstance(sample["ok"], bool)
        assert isinstance(sample["reason"], str) and sample["reason"]
        assert isinstance(sample["detail"], str) and sample["detail"]


def test_no_double_settle():
    # R12 第二次结算被拒绝，占用和胜出者都不再变化。
    ledger = Ledger(1000)
    ledger.open_window(960)
    first = ledger.register("海燕", "带鱼", 300, "05:00")
    lot_id = first["data"]["lot_id"]
    ledger.bid(lot_id, "甲", 100, 10)
    done = ledger.settle(lot_id)
    assert done["reason"] == "WIN"
    used = ledger.used_kg
    again = ledger.settle(lot_id)
    assert again["reason"] == "ALREADY_SETTLED"
    assert ledger.used_kg == used
    assert again["data"]["winner"] == "甲"
    assert ledger.bid(lot_id, "乙", 999, 11)["reason"] == "LOT_CLOSED"
'''
