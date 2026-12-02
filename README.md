# 弦枢 Helix

一个严格多 Agent 的研发运行时内核：角色、顺序、工具权限和工件能力由 `agents/` 下的声明决定；角色之间只走 A2A/1 信封，移交按 `consumes` 路由，冲突进仲裁。

> 定位：可运行的原型与作品集项目，不是多租户平台，也不是通用产品。证据和边界都写在下面。

## 它是什么

- **声明式多 Agent**：加一个角色只需新增 `agents/<id>/AGENT.md`、`tools.json` 和技能，不改 Python。
- **两种推进方式**：港记、分账、签到三场用录制步骤，离线可复现；新委托走真实模型，每拍自己选动作。
- **同一套内核**：自带节拍引擎 `helix run` 或 LangGraph 图 `helix graph`，两条路每拍动作逐条一致。
- **有治理**：角色权限、工件归属、上下文预算、协议校验、门禁、验收契约、失败复核。
- **有评测**：四个方向、固定委托、重复轮次，结果写进 `workspace/evals/`。

## 它不是什么

- 不是多租户平台：单进程、运行态在内存，没有鉴权、并发控制和任务队列。
- 不能从快照续跑：`run.json` 是审计记录；LangGraph 的 `MemorySaver` 也只在进程内有效。
- 不是通用 SWE Agent：真模型只在四类小样本委托上验证过，每项 3 轮，失败轮次仍存在。
- 工具没有沙箱：`code.write` 只做路径前缀检查；编码代理是外部命令。

## 快速开始

```bash
py -3 -m pip install -r requirements.txt
py -3 -m pytest
py -3 -m helix run                  # 港记，录制步骤
py -3 -m helix run --scenario tab   # 分账
py -3 -m helix run --scenario streak
py -3 -m helix graph --scenario harbor
py -3 -m helix dispute              # 冲突 + 人工裁决
py -3 -m helix serve                # 调度台 http://127.0.0.1:8765
```

当前测试：**98 passed**。

接真实模型（Windows PowerShell）：

```powershell
Copy-Item .env.example .env
# 编辑 .env，填 HELIX_MODEL_BASE_URL / HELIX_MODEL_API_KEY / HELIX_MODEL_NAME
py -3 -m helix doctor
py -3 -m helix live --brief "写一个 greet(name)，返回「你好，」加名字，始终保留中文逗号。"
```

`.env` 已被 `.gitignore` 忽略。当前默认配置对应 DeepSeek：`deepseek-chat @ https://api.deepseek.com/v1`。

## 两条路

| 命令 | 是否调用模型 | 用途 |
|---|---|---|
| `helix run` / `helix graph` | 不调用 | 三场录制场景，回归基线和演示 |
| `helix live` | 调用 | 新委托，模型每拍选一个动作 |
| `helix eval` | 调用 | 重复跑固定委托，记录通过率、拍数、耗时 |

录制场景不是“假装自主”：它们用来证明机制没坏，结果可复现。真模型路径则用来验证“在权限和协议约束下能不能收敛”。

## 接模型

`helix live` 和 `helix eval` 通过 `helix/model_client.py` 调用 OpenAI 兼容接口。配置只从环境变量或仓库根的 `.env` 读取：

```bash
HELIX_MODEL_BASE_URL=https://api.deepseek.com/v1
HELIX_MODEL_API_KEY=...
HELIX_MODEL_NAME=deepseek-chat
```

没配模型时，`live` 直接拒绝开场，不会用假回复往下演。要让它调用外部编码代理，再配 `HELIX_CODER_COMMAND`；不配时模型仍可用 `code.write` 自己写源码。

命令行遇到请示会逐条询问，也可以预填：

```bash
py -3 -m helix live --brief "..." --max-beats 16 --answer "Q1=保留|保留中文逗号|委托方要求"
```

`--answer` 可以写多条，格式是 `问题编号=选择|口径|理由`。

## 一场港记会经历什么

场景是北港渔协的冷库账本：渔船登记批次，窗口里出价，每批只能成交一次，结果要能解释。委托书故意没写死四件不可逆的事：同价怎么判、能不能拆批、库容何时占用、买方能不能改口。

1. 调度钉上使命和纪律，然后空转。
2. 需求分析师建立卷宗；待裁决的需求保持阻塞。
3. 方案架构师看见阻塞项，用自己的决定编号发请示；他不能调用 `stakeholder.ask`。
4. 只有分析师能向委托方取口径，把裁决写入公共裁决录，再答复。
5. 架构师检索自己的知识库，提交领域模型和 ADR，并自己做门禁。
6. 门禁通过的那一拍，测试先写 `tests/test_ledger.py`（不读代码、不跑 pytest），开发同时写初稿。
7. 下一拍测试发现代码版本变了才跑 pytest；成交释放失败，复核信只寄给开发。
8. 开发按知识库修复，测试再跑新代码，通过后写入验收报告。

谁在这一拍醒来，由信箱和卷宗决定；看板仍按需求 → 方案 → 测试 → 开发记录。同一拍不是多线程。

## 架构

### 谁决定下一拍

上场顺序来自 `agents/*/AGENT.md` 的 `order`；谁有活由 `helix/policies.py` 逐个判定：信箱里有没有可处理的信、卷宗到了哪一步、自己还差什么。没有活的角色留一条空转记录。

决策方式写在 `decider`：`scripted` 的角色走脚本步骤，其余由场景 `record` 决定，新委托交给模型。

移交不写死收件人：发布工件后，运行时查每个技能声明的 `consumes`，把移交广播给所有消费它的角色；冲突的负责人从交接信发送方或工件产出者推导。暂停按 `pause_target` 声明生效。

### 协议

角色之间只有 A2A/1 信封：`task`、`handoff`、`clarify`、`clarify_reply`、`critique`、`escalate`、`notice`。每人一个收件箱。

答复必须带裁决编号，复核必须带失败项；请示可以声明 `expects.kind`，对不上会被退回。主动发出的信带 `payload.initiative = true`，并用决定编号填 `caused_by`。

### 上下文

每个角色有预算和单次读取上限，例如架构师 4200 / 1600，写在 `AGENT.md`。

上下文包始终带使命、纪律、完整裁决和需求索引。超过 280 刻度的切片不会自动装入；术语表比读取上限还大，即使用工具读整卷也会被拒绝。更早的信压成摘要，裁决常驻，预算再小也不丢。

### Harness

每个角色一个目录：

- `AGENT.md`：身份、预算、工具上限，正文是纪律。
- `skills/*.md`：这一回合能处理的消息类型、允许的工具，以及 `consumes/produces`。
- `knowledge/*.md`：只属于这个角色。
- `tools.json`：和 `AGENT.md` 的工具名单必须一致。

运行时取技能名单和角色名单的交集。分析师才能问委托方；初稿技能不能查知识库；开发写不了 `tests/`，测试写不了 `src/`。

### 新增一个 Agent

在 `agents/` 下新建目录，写 `AGENT.md`（`id/name/voice/budget/fetch_cap/order/tools`，可选 `decider`、`pause_target`）和 `tools.json`；技能 frontmatter 用 `kinds/goals` 声明接什么信，用 `consumes/produces` 声明吃哪件工件。

内核按 `order` 排队、按 `consumes` 路由、按 `produces` 找冲突负责人，不需要改 Python。场景在 `scenario.json` 的 `agents` 里声明参战名单；业务代码放在场景目录的 `domain.py`，内核按路径加载。

现成例子：`agents/auditor` 是第六个参与者，只在 `streak` 场景加载；`scenarios/harbor/domain.py` 是业务模板。

### 接到 LangGraph

`helix/framework/langgraph_runner.py` 把同一场场景包成标准 `StateGraph`。每个参与者是独立节点，同一拍按 `order` 依次经过，收拍后由条件边决定继续还是结束：

```
START → open_beat → agent_conductor → agent_analyst → … → close_beat
              ↑                                              │
              └──────────── 未验收：开下一拍 ──────────────────┘
                                                     accepted / failed → END
```

`Engine` 仍是唯一事实源：`beat()` 被拆成 `begin_beat / tick_in_beat / end_beat` 并串起来，行为不变。`tests/test_langgraph_runner.py` 核对图跑法与直接调引擎的拍数和每拍动作逐条相同。

```bash
py -3 -m helix graph --scenario harbor
```

没装 LangGraph 时只有这个子命令不可用，`run`、`serve` 和测试不受影响。

## 冲突与仲裁演示

`scenarios/dispute` 是奇偶判定：测试断言 `is_even(3)` 为 False，初稿却把所有数都判成偶数。同一组失败一出现，相关角色停手，冲突写进卷宗；人工裁决后任务回到负责人，修复稿通过验收。

```bash
py -3 -m helix dispute
```

```text
冲突 X-001：同一组失败已经出现 1 次：test_odd
当事角色：verifier、implementer  负责人：implementer
裁决：按测试口径修复（以验收测试为准）

accepted  阶段=accept  拍数=6
裁决记录：A-X-001=以验收测试为准
```

裁决可以通过参数改写：

```bash
py -3 -m helix dispute --choice "按测试口径修复" --label "以验收测试为准" --rationale "测试是委托方接受的验收标准。"
```

这是录制场景，冲突和修复稿都是固定的，用来证明仲裁链路能跑通，不代表模型会自己判断该不该升级。`tests/test_dispute.py` 覆盖了“开仲裁 → 裁决 → 回到负责人 → 验收”的全过程。

## 真模型路径的硬规则

- 工件只能由声明了这项产出的角色发布；越权发布会被拒绝并回传到下一拍。
- 同一工具、同一组参数连做三次会被退回，逼模型换一种推进方式。
- 检索整场最多两次；门禁失败的原因会回传，模型要逐条修订。
- 已经答复过的裁决不重复答复；裁决齐了下一步就是发布 `prd`。
- 门禁通过之前不能写代码，也不能跑测试；测试通过后由运行时写验收报告。

非法 JSON、越权工具会被拒绝并留到下一拍，运行继续；接口连不上才会中断。

## 评测

```bash
py -3 -m helix eval --suite evals/basic --runs 3 --max-beats 16
py -3 -m helix eval --suite evals/basic --only 02-add --runs 3
py -3 -m helix eval --suite evals/repair --runs 3 --max-beats 16
py -3 -m helix eval --suite evals/basic --runs 2 --max-beats 16 --relaxed
```

`--relaxed` 关闭工件归属、重复动作退回、检索上限和答复去重，用来做对照；门禁和工具名单仍然保留。

每条用例重复 `--runs` 次，记录状态、拍数、耗时，以及请示（问）、复核（修）、工件读取（读）的次数。`accepted` 算过程收敛；遇到请示记 `blocked`；没配模型记 `no_model`。明细写到 `workspace/evals/<时间>.json`。

**外部断言（`正` 列）**：每个用例的同名 `.json` 里有一份 `oracle`，写明函数名和固定用例。跑完后评测另起一个进程，把 `src/*.py` 里的真实函数按用例调一遍，结果记成 `oracle_passed`。`accepted` 只说明模型自己写的测试通过了；`expect.oracle` 为真时，外部断言也通过才算这一轮通过。断言只认函数名，不依赖模型把文件命名成什么。

```json
{
  "oracle": {
    "call": "greet",
    "cases": [{"args": ["小明"], "returns": "你好，小明"}]
  },
  "expect": {"status": "accepted", "oracle": true}
}
```

`expect_error: true` 的用例要求实现抛出异常，用来检查边界条件；断言进程有 30 秒超时。

最近一次真模型实跑（2026-12-02，`deepseek-chat`，每项 1 轮，`--max-beats 16`）：

| 评测集 | 过程通过 | 外部断言 | 发生了什么 |
|---|---|---|---|
| `evals/basic` | 3/3 | 3/3 | 三段简单委托都跑到验收，固定用例也全部正确 |
| `evals/ambiguous` | 1/1 | 1/1 | 先请示、拿到裁决，再完成 |
| `evals/repair` | 0/1 | 0/1 | 任务本身没有歧义，模型仍发了请示，停在第 1 拍 |
| `evals/long` | 0/1 | 1/1 | 代码通过外部断言，但它自己写的测试/验收没收敛，16 拍卡住 |

合计：过程 4/6，外部断言 5/6。两个失败都不是内核崩了，而是模型行为：`repair` 多问了不该问的，`long` 自己写的验证把正确的代码挡住了。这说明两列必须分开看——只看 `accepted` 会把 `long` 判死，只看代码会把 `repair` 判活。

每项只有 1 轮，不能当成功率；同一用例多跑几轮结果会波动（旧记录里 `repair` 和 `long` 各有 2/3 的时候）。要下结论就加 `--runs 3` 重跑。

### 对照：受约束 vs 放开

同一批 `basic` + `repair`，各 2 轮，只差 `--relaxed`：

| 配置 | 通过 | 平均拍数 | 重复发布 |
|---|---|---|---|
| 受约束 | 2/8 | 11.3 | 1 |
| 放开 | 5/8 | 7.7 | 9 |

初步对照**不支持**“约束提升成功率”：这组样本里放开反而完成得更多、更快，但重复发布从 1 次升到 9 次。约束的价值更像是减少越权和乱发，而不是保证做完。样本只有 8 轮，不能下因果结论；换模型或换任务后需要重跑。

用例旁边可以放同名 `.json`：

```json
{
  "answers": {"Q1": ["选择", "口径", "理由"], "*": ["兜底选择", "口径", "理由"]},
  "faults": {"test_run_failures": 1},
  "expect": {"clarify": true, "min_decisions": 1, "min_critiques": 1, "max_read_marks": 1600}
}
```

`answers` 预填请示，`"*"` 兜住模型自己起的问题编号；`faults.test_run_failures` 让前几次 `test.run` 直接失败，用来验证复核与修复；`expect` 只报告偏差，不改运行状态。

## 调度台与落盘

```bash
py -3 -m helix serve
py -3 -m helix runs
```

调度台在 <http://127.0.0.1:8765>，页面是 `web/index.html`、`web/app.js`、`web/styles.css`，原生 HTML/CSS/JS，没有构建步骤。它是单用户本地控制台，不是对外服务。

主画面每个参战角色一条泳道，同一拍的动作带同一个节拍号；左侧「待处理」按人分开。可以逐步，也可以一次跑完；验收后卷宗里能看到初稿和修订稿。文本框里可以贴新委托，走模型那条路，遇到请示在页面上等人答复。

运行状态落在 `workspace/<run>/run.json`：开场写一份 `ready`，之后每拍覆盖。进程退出能看到停在哪，但还不能从快照续跑。

## 三场录制场景与边界

- `harbor`：港记冷库账本，演示请示、门禁、测试先行、失败复核、修复和验收。
- `tab`：分账。少喝算不算半份、余数归谁仍要请示；方案对齐那一拍测试先写用例，开发把任务交给编码代理；初稿余数给错，测试失败后只打回开发，再验收。
- `streak`：签到，带独立的 `auditor`，验证“加角色只加声明”。

分账也说明边界：需求卷宗、方案、测试文稿和编码代理的两稿源码都是录好的，放在 `scenarios/tab/`。`code.delegate` 可以换成外部命令：命令读取工作目录里的 `.helix_task.json`，从标准输出交回文件。

可以这样讲：

> 做了一个严格多 Agent 的研发运行时：参与者从目录声明顺序、决策方式和工件能力；任意角色通过 A2A 信封互发消息，移交按工件能力路由；同一组失败不收敛会转仲裁，裁决按卷宗记录的负责人回到流程。

不能写成“通用平台”。三场演示的规则和代码模板是事先写好的；真模型只在 `live` 路径、四类小样本委托上验证过。

## 开发注意

`agents/implementer/skills/draft.md` 里的 `release_on_settle` 是港记的回归开关：测试假定初稿不会释放库容。改它之前先确认测试和场景预期，改完改回去。
