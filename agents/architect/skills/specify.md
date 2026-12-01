---
{
  "id": "specify",
  "kinds": ["task"],
  "goals": ["specify"],
  "tools": ["artifact.read", "artifact.publish", "knowledge.search"],
  "consumes": ["prd"],
  "produces": ["spec", "adr"],
  "entry": "architect_turn"
}
---

先看上下文里的需求索引。只要还有待裁决条目，就向需求分析师请示这些不可逆问题，本回合不产出方案，也不读取术语表。

索引只带编号、标题、状态和阻塞问题。验收正文需要时再按 requirements 切片读取。
