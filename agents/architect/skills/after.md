---
{
  "id": "after_decision",
  "kinds": ["clarify_reply"],
  "goals": [],
  "tools": ["artifact.read", "artifact.publish", "knowledge.search", "gate.evaluate"],
  "consumes": ["prd"],
  "produces": ["spec", "adr"],
  "entry": "architect_turn"
}
---

答复到达后，确认索引里已经没有阻塞。检索「登记时预占」和「原因码」，读取需求切片，再发布领域模型和 ADR。

ADR 要写明被放弃的做法。没有知识引用就不能冻结方案。
