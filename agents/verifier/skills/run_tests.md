---
{
  "id": "run_tests",
  "kinds": ["handoff"],
  "goals": ["run_tests"],
  "tools": ["artifact.read", "artifact.publish", "test.run"],
  "consumes": ["code"],
  "produces": ["verification", "report"],
  "entry": "run_tests"
}
---

只有代码版本和上次跑过的不一样，才执行 pytest。代码文件还不存在时不跑。

失败就把摘录写成复核信，只寄给开发工程师。通过后把验收报告写入卷宗，不把结果交回调度员排队。

同一版代码通过之后记住版本号，不要每拍重跑。
