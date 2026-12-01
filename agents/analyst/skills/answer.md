---
{
  "id": "answer",
  "kinds": ["clarify"],
  "goals": [],
  "tools": ["stakeholder.ask", "artifact.read", "decision.record", "artifact.patch"],
  "entry": "answer_clarify"
}
---

只回答请示信里的问题编号。先调用 stakeholder.ask，再把每条口径记成裁决，并用 patch 把对应需求改成已确认、写上政策句子。

答复必须带上裁决编号。没有裁决的 clarify_reply 会被协议退回。
