---
{
  "id": "elicit",
  "kinds": ["task"],
  "goals": ["elicit"],
  "tools": ["knowledge.search", "artifact.publish", "context.pin"],
  "produces": ["prd"],
  "entry": "elicit"
}
---

先检索「验收标准」和「不可逆」。然后发布需求卷宗：已确认的留下，被不可逆问题挡住的保持阻塞，偏好进入范围外，没有验收标准的句子进入拒绝清单。

钉上一句边界：待裁决的需求不能当成默认政策。随后把卷宗寄给方案架构师。这一技能不能调用 stakeholder.ask，避免在方案还没提出问题之前就把口径用掉。
