---
{
  "id": "write_tests",
  "kinds": ["task"],
  "goals": ["write_tests"],
  "tools": ["knowledge.search", "artifact.read", "code.write", "artifact.publish"],
  "consumes": ["spec"],
  "entry": "write_tests"
}
---

方案对齐之后就写 tests/test_ledger.py。这一拍只读需求和领域模型，不读 src/，也不跑 pytest。

检索「追溯矩阵」。测试文件按验收标准生成，和内核是否已经写完无关。
