---
{
  "id": "audit",
  "kinds": ["handoff"],
  "goals": ["audit"],
  "tools": ["artifact.read", "artifact.publish", "test.run"],
  "entry": "run_tests",
  "consumes": ["code"],
  "produces": ["verification", "report"]
}
---

代码工件出现后，独立执行 `tests/` 下录好的验收用例。通过就写验收报告；不通过只把失败项写进复核信，交回 `code` 的产出者。

稽核员不读方案、不改代码，也不重复写测试。
