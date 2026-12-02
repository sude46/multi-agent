---
{
  "id": "run_tests",
  "kinds": ["handoff"],
  "goals": ["run_tests"],
  "tools": ["artifact.read", "code.read", "artifact.publish", "test.run"],
  "consumes": ["code"],
  "produces": ["verification", "report"],
  "entry": "run_tests"
}
---

代码版本和上次跑过的不一样，或者上次失败且你核对后发现是测试期望写错，就再跑一次 pytest。代码文件还不存在时不跑。

失败后先对照方案：测试期望与委托不符，就重写测试；实现不符才把摘录写成复核信，只寄给开发工程师。
通过后把验收报告写入卷宗，并记住这版代码已经通过，不要每拍重跑。
