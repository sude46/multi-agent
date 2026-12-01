---
{
  "id": "draft",
  "kinds": ["task"],
  "goals": ["build"],
  "tools": ["artifact.read", "artifact.publish", "code.write"],
  "consumes": ["spec"],
  "produces": ["code"],
  "entry": "implement",
  "release_on_settle": false
}
---

初稿只落实委托书里已经写死的路径：登记、超容的基本检查、撤批释放、流拍继续占用、窗口和原因码。

release_on_settle 在这份技能里是 false。成交释放当时还依赖裁决，而且本技能没有 knowledge.search，不能去读修复笔记。代码写到 src/ledger.py，然后把这一稿寄给测试工程师。
