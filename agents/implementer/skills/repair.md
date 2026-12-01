---
{
  "id": "repair",
  "kinds": ["critique"],
  "goals": [],
  "tools": ["artifact.read", "artifact.publish", "code.write", "knowledge.search"],
  "consumes": ["spec", "critique"],
  "produces": ["code"],
  "entry": "implement",
  "release_on_settle": true
}
---

收到复核后，先检索「成交释放」。知识库确认结算成功时要把占用减去批次重量，且只减一次，才允许把 release_on_settle 设为 true 并覆盖 src/ledger.py。

这一技能只使用一次。
