# 弦枢 Helix

弦枢是一个严格多 Agent 的研发运行时内核（L2「有来有回」）。内核不认识角色名：参与者、上场顺序、决策方式和工件能力都由 `agents/` 下的声明决定；消息走 A2A/1 信封，移交按 `consumes` 路由，冲突写卷宗等人工裁决。

这一版有两种推进方式。港记、分账、签到三场演示用录制步骤，离线可复现，是回归基线；新委托交给模型，每一拍在允许的动作里选一个。两种方式共用同一个内核：新增 Agent 只需加声明，不必改 Python；场景用 `record`/`brain` 步骤声明自己的行为。

## 现在能做什么

- 三场录制回归：`harbor`、`tab`、`streak`，不配模型也能跑完验收。
- 新委托走模型：命令行 `helix live` 或调度台文本框，每拍由模型选动作；没配模型直接拒绝开场。
- 两种推进方式：自带节拍引擎 `helix run`，或 LangGraph 图 `helix graph`，两条路的每拍动作逐条一致。
- 运行落盘：开场与每拍写 `workspace/<run>/run.json`，`helix runs` 列出已落盘的运行。
- 评测集：`evals/basic` 下是固定委托，`helix eval` 重复跑并记录通过率、拍数和耗时。
- 本地调度台：`helix serve` 打开 <http://127.0.0.1:8765>，页面在 `web/`，原生 HTML/CSS/JS，没有构建步骤。

## 还不是什么

- 不是多租户平台：单进程、运行态在内存，没有鉴权、并发控制、任务队列。
- 不能从快照续跑：`run.json` 是审计记录；LangGraph 的 `MemorySaver` 也只在进程内有效。
- 三场录制场景不是自主决策；模型自主只在 `live` 路径，四个方向各有 3 轮小样本结果，复杂任务还没验证。
- 工具没有沙箱：`code.write` 只做路径前缀检查，编码代理是外部命令。

## 一场港记会经历什么

场景是北港渔协的冷库账本。渔船登记批次，窗口里出价，每批只能成交一次，结果要能解释。委托书故意没写死四件不可逆的事：同价怎么判、能不能拆批、库容何时占用、买方能不能改口。

谁在这一拍醒来，由信箱和卷宗决定；看板仍按需求 → 方案 → 测试 → 开发 记录。同一拍不是多线程。

1. 调度钉上使命和纪律，然后空转。
2. 需求分析师自己建立卷宗。待裁决的需求保持阻塞。术语表很厚，只是档案。
3. 方案架构师看见阻塞项，用自己的决定编号发请示。他不能调用 `stakeholder.ask`。
4. 只有分析师能向委托方取口径，把裁决写入公共裁决录，再答复。
5. 方案架构师检索自己的知识库，提交领域模型和 ADR，并自己做门禁。
6. 门禁通过的那一拍，测试先按验收标准写下 `tests/test_ledger.py`（不读代码、不跑 pytest），开发同时写下初稿。初稿的 `release_on_settle` 是 false，而且这一技能不能检索知识库。
7. 下一拍，测试看见代码版本变了才跑 pytest。成交释放失败。复核信只寄给开发。
8. 需求和方案从这一拍起空转。开发的修复技能必须先搜到「成交释放」，再把开关设为 true。
9. 测试再跑一版新代码。通过后自己把验收报告写入卷宗。

## 谁决定下一拍

内核不认识角色名。每拍上场顺序来自 `agents/*/AGENT.md` 的 `order`；谁有活由场景策略 `helix/policies.py` 逐个判定：信箱里有没有可处理的信、卷宗到了哪一步、自己还差什么。没有活的角色留一条空转记录，顺序只影响看板。

角色的决策方式写在 `decider`：`scripted` 的角色（例如只钉一次使命的调度员）走脚本步骤，其余角色由场景 `record` 里的步骤决定，新委托里交给模型。

行为归属场景：港记用 `scenarios/harbor/record.json`，分账与签到用 `brain.json`，新委托用内联 `record`。三场统一由 `helix/strategies/recorded.py` 解释；内核不再加载场景策略插件，也没有任何角色分支。港记的业务模板（领域模型、源码模板、验收用例）放在 `scenarios/harbor/domain.py`，装载时按路径加载；`helix/` 里没有任何 `import` 场景业务的地方。

移交不再写死收件人。方案发布后，运行时查每个技能声明的 `consumes`，把移交广播给所有消费 `spec` 的角色；复核失败的负责人从当前交接信的发送方（或 `code` 的产出者）推导。仲裁也不再查归因表：冲突卷宗自己记录 `owner`，裁决把任务送回它。

暂停按声明生效：只有 `pause_target: true` 的参与者会被「暂停调度员」影响，其余角色照常推进。

协作配置在 `scenarios/*/scenario.json` 的 `collaboration` 段，现在只剩追击配额、往返上限和仲裁开关；归因表已经删除。

## 接到 LangGraph

内核之外还有一层可选的适配层 `helix/framework/langgraph_runner.py`，把同一场场景包成标准的 LangGraph `StateGraph`。每个参与者是一个独立节点 `agent_<id>`，同一拍按 `order` 依次经过，收拍后由条件边决定继续下一拍还是结束：

```
START → open_beat → agent_conductor → agent_analyst → … → close_beat
              ↑                                              │
              └──────────── 未验收：开下一拍 ──────────────────┘
                                                     accepted / failed → END
```

`Engine` 仍是唯一事实源：开拍、逐角色推进、收拍被拆成 `begin_beat / tick_in_beat / end_beat`，`beat()` 只是把它们串起来，行为和以前完全一致。检查点用 `MemorySaver`，只在当前进程内有效；进程退出后 `run.json` 还能查，但不能从它续跑。`tests/test_langgraph_runner.py` 会核对图跑法与直接调引擎的拍数和每拍动作逐条相同。

```bash
py -3 -m helix graph --scenario harbor
py -3 -m helix graph --scenario streak
```

这条命令会先打印图的节点与连边，再按拍打印每个角色做了什么。没有装 LangGraph 时只有这个子命令不可用，`run`、`serve` 和测试不受影响。

## 可以怎么说

做完并看到测试记录之后，可以写：

> 做了一个严格多 Agent 的研发运行时内核。参与者从目录声明上场顺序、决策方式和工件能力；任意角色可以通过 A2A 信封互发消息，移交按工件能力路由；同一组失败不收敛会转仲裁，裁决按卷宗记录的负责人回到流程；调度员停掉后其余角色仍能跑到验收。

还有两句不能写。这些角色不会自己想需求、自己做架构。港记的规则和代码模板是事先写好的。港记和分账也不会去叫模型。新委托可以接一个共享模型，但模型只负责在允许的动作里选下一拍。内核是通用的，两个演示场景的实例不是。

## 分账这场证明了什么

`py -3 -m helix run --scenario tab` 走同一套循环和信箱，委托只是一段散文。少喝算不算半份、余数归谁，仍然要请示，只有需求分析师能问委托方。方案对齐的那一拍，测试先把录好的用例写入 `tests/`，开发把方案交给编码代理，不调用港记的 `render_ledger`。初稿把余数给了最后一人，测试失败后只打回开发，代理交回修复稿后再验收。

这场还不是通用平台。需求卷宗、方案、测试文稿和编码代理的两稿源码都是事先录好的，放在 `scenarios/tab/`。`code.delegate` 可以换成外部命令：命令读取工作目录里的 `.helix_task.json`，从标准输出交回文件。默认测试用的是录好的稿，不调用本机的 OpenCode 或 Pi。在一场没有录好稿的新需求被做完之前，简历不要写成通用平台。

## 评测

`evals/basic` 里是三段没有歧义的委托。改提示词、换模型或动内核之后，用它看能力有没有退步：

```bash
py -3 -m helix eval --suite evals/basic --runs 2
py -3 -m helix eval --suite evals/basic --only 02-add --runs 3
```

每条用例重复 `--runs` 次，记录状态、拍数、耗时，以及请示（问）、复核（修）、工件读取（读）的次数。`accepted` 算通过；遇到请示记 `blocked`（评测不替人回答）；没配模型记 `no_model`。明细写到 `workspace/evals/<时间>.json`。

四个方向的最近结果（每项 3 轮，`--max-beats 16`）：

| 评测集 | 通过 | 说明 |
|---|---|---|
| `evals/basic` | 8/9 | 简单、无歧义委托 |
| `evals/repair` | 2/3 | 注入一次测试失败，看复核与修复 |
| `evals/ambiguous` | 2/3 | 先请示、有裁决、再完成 |
| `evals/long` | 2/3 | 多需求长委托，读取不超预算 |

样本只有 3 轮，不能当成通用成功率。失败轮次和原因保留在 `workspace/evals/` 的报告里。

用例旁边可以放一个同名 `.json`：

```json
{
  "answers": {"Q1": ["选择", "口径", "理由"], "*": ["兜底选择", "口径", "理由"]},
  "faults": {"test_run_failures": 1},
  "expect": {"clarify": true, "min_decisions": 1, "min_critiques": 1, "max_read_marks": 1600}
}
```

`answers` 预填请示，`"*"` 兜住模型自己起的问题编号；`faults` 是评测用的失败注入，`test_run_failures` 会让前几次 `test.run` 直接返回失败，用来验证复核与修复链路；`expect` 只报告偏差，不改运行状态。想加用例，往对应的 `evals/<方向>/` 放一个 `.md` 就行。

真模型路径上的硬规则：

- 工件只能由声明了这项产出的角色发布；越权发布会被拒绝并回传到下一拍。
- 同一工具、同一组参数连做三次会被退回，逼模型换一种推进方式。
- 检索整场最多两次；门禁失败的原因会回传，模型要逐条修订。
- 已经答复过的裁决不重复答复；裁决齐了下一步就是发布 `prd`。

## 接模型

新委托和港记、分账分开。调度台里「开始运行」仍是港记。下面的文本框才是新委托：五个角色里，除了调度员钉委托书，其余每一拍由同一个模型选一个动作。模型没配好时，这场直接拒绝，不会用假回复往下演。

在启动 `py -3 -m helix serve` 的环境里设置这三个变量，不要写进仓库：

```bash
HELIX_MODEL_BASE_URL=https://你的兼容地址/v1
HELIX_MODEL_API_KEY=密钥
HELIX_MODEL_NAME=模型名
```

地址要兼容 OpenAI 的 `/chat/completions`。密钥只放在环境变量里，接口状态只回模型名和地址。

命令行也能跑新委托，模型每一拍自己选动作，遇到请示会逐条问人：

```bash
py -3 -m helix live --brief "写一个 greet(name)，返回「你好，」加名字，始终保留中文逗号。"
py -3 -m helix live --brief "..." --max-beats 12 --answer "Q1=保留|保留中文逗号|委托方要求"
```

`--answer` 可以写多条，格式是 `问题编号=选择|口径|理由`；没预填的请示会在终端里问。模型没配好时这场直接拒绝，不会用假回复往下演。

模型只能回一个 JSON：空转、调用本角色已有的工具，或发一封协议里的信。非法 JSON、越权工具会被拒绝并留到下一拍，运行继续。接口连不上才会中断。新委托没有预录口径，`stakeholder.ask` 不能当答案用，要问人就发请示。请示出现在调度台上，由你写下口径和理由，裁决才入卷。门禁通过之前不能写代码，也不能跑测试。选了 `code.delegate` 才会调用编码代理；没设置 `HELIX_CODER_COMMAND` 时，这一拍得到明确错误，不会偷偷生成源码。测试通过后，运行时写下这场自己的验收报告。

假模型可以走完一场小委托，用来证明这条路通。那仍然是安排好的动作，不是通用。真模型已经跑通简单、修复、模糊、长上下文四个方向，但每项只有 3 轮，失败轮次仍存在；不能据此写成通用平台。

## 协议

角色之间只有 A2A/1 信封：`task` 派工、`handoff` 移交、`clarify` 请示、`clarify_reply` 答复、`critique` 复核、`escalate` 升级、`notice` 侧记。每人一个收件箱。

答复必须带裁决编号，复核必须带失败项。请示可以声明 `expects.kind`，对不上的回信会被退回。主动发出的信带 `payload.initiative = true`，并用决定编号填上 `caused_by`。没有这编号的信仍然会被 `validate_message` 拒绝。

## 上下文

每个角色有预算和单次读取上限。架构师是 4200 / 1600，写在 `agents/architect/AGENT.md`。

上下文包始终带上使命、纪律、完整裁决和一行一条的需求索引。超过 280 刻度的切片不会自动装入，只留在目录里。术语表比 1600 还大，所以即使用工具读取也会被拒绝。这样架构师必须按 `requirements` 切片取自己需要的那一页，而不能把整本档案拖进回合。

更早的信会压成一行摘要。摘要里没有原始 payload，裁决则留在常驻区，预算再小也不丢。

## Harness

每个角色一个目录：

- `AGENT.md`：身份、预算、工具上限。正文是给人读的纪律。
- `skills/*.md`：这一回合能处理的消息类型，以及允许的工具。开发的初稿和修复是同一段程序、两份名单，`release_on_settle` 写在技能 frontmatter 里。
- `knowledge/*.md`：只属于这个角色。
- `tools.json`：和 `AGENT.md` 的工具名单必须一致。`code.write` 还有路径前缀。

运行时取技能名单和角色名单的交集。分析师才能问委托方。初稿技能点不了知识库。开发写不了 `tests/`，测试写不了 `src/`。

工具的名字和用途在 `agents/tool_catalog.json`，说明在 `agents/TOOLS.md`。

## 新增一个 Agent

在 `agents/` 下新建目录，写 `AGENT.md`（`id/name/voice/budget/fetch_cap/order/tools`，可选 `decider`、`pause_target`）和 `tools.json`；技能 frontmatter 用 `kinds`/`goals` 声明接什么信，用 `consumes`/`produces` 声明吃哪件工件。

内核按 `order` 排队、按 `consumes` 路由移交、按 `produces` 找冲突负责人，不需要改任何 Python。场景在 `scenario.json` 的 `agents` 里声明参战名单，团队互相隔离：港记和分账不加载 `auditor`，签到场才带上它。要换一套整体行为，改场景的 `record`/`brain` 步骤即可；只有需要新的决策原语时才动 `helix/strategies/recorded.py`。要加自己的业务代码，就在场景目录放一个 `domain.py`（港记的就是例子），内核按路径加载、不写死场景名。任务包与验收契约放在 `helix/task.py`：场景在 `tasks` 里声明 `requires` 与 `checks`，验收时逐条核对，缺工件或切片不合格就不写报告。门禁需要哪些工件、跑哪些谓词由场景的 `gate` 段声明；没声明时才退回内核默认的四件套。

现成例子：`agents/auditor` 是第六个参与者，`scenarios/streak` 是第三个场景。两者都只新增声明与数据，内核没有改角色逻辑；`auditor` 只在自己的场景里独立跑验收，在港记、分账和新委托里根本不加载。

## 运行

```bash
py -3 -m pip install -r requirements.txt
py -3 -m pytest
py -3 -m helix run
py -3 -m helix run --scenario tab
py -3 -m helix run --scenario streak
py -3 -m helix graph --scenario harbor
py -3 -m helix live --brief "写一个 greet(name)，返回「你好，」加名字。"
py -3 -m helix runs
py -3 -m helix serve
py -3 -m helix doctor
```

调度台在 <http://127.0.0.1:8765>。页面就是 `web/index.html`、`web/app.js`、`web/styles.css`，原生 HTML/CSS/JS，没有构建步骤；`helix serve` 直接把这些文件发给浏览器。它是单用户的本地控制台，不是对外服务：没有登录，运行态在进程内存里，重启后只能从 `workspace/*/run.json` 看历史。

先看委托书，再「开始运行」。主画面里每个参战角色一条泳道，同一拍的动作带同一个节拍号。左侧「待处理」按人分开。逐步是往前一拍，也可以一次跑完。验收之后，卷宗里能看到内核的两稿：初稿少一次库容释放，修订稿补上。界面上的阶段是从卷宗推出来的，不负责叫醒下一个角色。文本框里可以贴一段新委托，走模型那条路；遇到请示会在页面上等人答复。

运行状态会落在工作目录的 `run.json`：开场先写一份 ready，之后每拍覆盖一次，所以进程退出也能看到这场停在哪。`py -3 -m helix runs` 列出已落盘的运行。这是审计快照，还不能从快照续跑；续跑要先把引擎状态做成可恢复的。

接真实模型时，设置 `HELIX_MODEL_BASE_URL`（带 `/v1`）、`HELIX_MODEL_API_KEY`、`HELIX_MODEL_NAME`，再运行 `py -3 -m helix doctor` 自检；要让它真写代码，还要配 `HELIX_CODER_COMMAND`。三场录制场景不需要这些。也可以复制 `.env.example` 为 `.env` 填三行，`.env` 已被 `.gitignore` 忽略。

把 `agents/implementer/skills/draft.md` 里的 `release_on_settle` 改成 `true` 并给这个技能加上 `knowledge.search` 之前，修复回合不会消失：初稿技能本身就不被允许去读那条知识。只改布尔值而不改名单，修复技能仍是唯一能读「成交释放」的实现技能；初稿会按新的开关生成代码。改完记得改回去，测试假定初稿不会释放。
