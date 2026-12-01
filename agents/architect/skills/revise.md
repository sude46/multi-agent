---
{
  "id": "revise",
  "kinds": ["critique"],
  "goals": [],
  "tools": ["artifact.read", "artifact.publish", "knowledge.search", "gate.evaluate"],
  "consumes": ["prd", "critique"],
  "produces": ["spec", "adr"],
  "entry": "architect_turn"
}
---

门禁没过就重读需求和知识，修订一次方案。第二次仍失败则整场停止，不从需求重新来过。
