# 弦枢 Helix：严格多 Agent 通用内核

## Context

原状是"多角色编排"：`Engine.beat()` 按固定 `BEAT_ORDER` 逐个 tick，每条边的方向写死在 `policy.py` / `menu_exec.py` / `live.py` 里；复核信只能从测试回到开发。它跑得通、测试全绿，但"下一拍由谁发起"由排班表决定，冲突只有"人回复澄清"一个出口。

目标：用**一个协作内核**替换固定节拍，把控制权交给信箱与工件状态；内核不认识角色名，参与者、顺序、决策方式和工件能力全部由声明决定；冲突可被显式仲裁；调度台能看到"谁触发了这一拍"。改造后 harbor/tab 仍是无模型可跑的确定性回归，live 是模型参与的同一内核。

## 定位

**改造后是什么**：一个严格多 Agent 的研发运行时内核。角色不是内核常量：新增 Agent 只需在 `agents/` 下加声明，内核按 `order` 排队、按 `consumes` 路由移交、按 `produces` 找冲突负责人。

**不是什么**：不是动态市场式多智能体（L3），不引入新依赖，不要求真实模型才能跑。两个演示场景的策略和代码稿仍是录好的；通用的是内核与声明机制。

**完成判据**（全部满足才算改完）：
1. `BEAT_ORDER` 只用于渲染排序，不再决定谁被派发；删除它不会让 harbor 跑不通。
2. 新增一条真实协作路径：测试可把方案打回架构师，架构师修订后重新过门禁并最终验收。
3. 冲突（同一 topic 双裁决 / 复核往返超限 / 门禁同一错误重复）会生成 dispute，人工裁决后流程继续并验收。
4. 旧 36 个测试保持绿；新增协作/仲裁/正确性测试全绿。
5. 无 `HELIX_MODEL_*` 时 `harbor`、`tab` 仍能跑到验收。

## 目标架构

```
scenario 配置 ──> Scheduler（ready 集合 + 派发顺序 + beat.trigger）
                      │
                      ├─ Policy（场景 record/brain 步骤，统一由 recorded 解释）→ decision
                      │
                      └─ Actions（publish_prd / answer / specify / implement / write_tests / run_tests / settle）
                             │
                             ├─ Box（工具闸门、预算、路径前缀）
                             └─ Arbiter（dispute 检测与裁决回写）
```

- **一"拍"= 一轮派发**：拍开始时快照 `code_rev`；只派 ready 角色，其余角色仍补 idle lane（顺序固定为 `conductor, analyst, architect, verifier, implementer`，前端与现有测试依赖这个形状与下标）。
- **控制反转**：ready 由"信箱里有无可处理的信 + 工件状态 + 角色目标"推导；scripted 用推导结果，model 恒 ready（保持每拍四问，`test_live.py` 依赖 `model.calls[4]`）。
- **回边数据化**：`scenario.json` 增加 `collaboration` 段；默认值为当前行为，显式开启后才允许上游质询。
- **动作单一实现**：`skillbook.py` 与 `menu_exec.py` 收敛成 `helix/actions.py` + 薄适配层，`REGISTRY` 的 entry 名字不变（harness 用它校验）。

## 关键结构

**Strategy 接口**：`decide(ctx: dict, agent_id: str) -> dict | None`，返回现有 decision 形状（`action/skill/because/initiative/message/consume + extra`），`None` 表示空转。`ctx` 复用 `loop._memory()`、`loop._board()` 与 `engine.pack_for()`。

**ready 规则**（scripted）：
- conductor：恒 ready；`paused` 时输出 idle，`because` 含"暂停"。
- analyst：有 `clarify` → answer；无 prd → elicit；否则 idle。
- architect：有 `critique` → revise（一次）；blocked 且未请示 → clarify；blocked 且已请示 → 停；有 prd 无 spec → specify；有 spec 未过门禁 → revise（一次）。
- verifier：`gate_ok` 且未写测试 → write_tests；`gate_ok` 且 `code_rev != last_code_rev` → run_tests；否则 idle。
- implementer：有 `critique` → repair；`gate_ok` 且无 code → draft；否则 idle。
- menu：只由 `step.when`（含 `inbox_kind`）与 `scratch["used"]` 决定，不复用 harbor 的 ready。
- live：恒 ready。

**collaboration 段**（缺省即 legacy）：
```json
{"level":"L2",
 "critique_attribution":{"tests":"implementer","gate":"architect","prd":"analyst"},
 "challenge_quota":{"analyst":1,"architect":2,"verifier":2,"implementer":1},
 "critique_round_limit":2,
 "dispute":{"enabled":true,"arbiter":"human","rule_fallback":"conductor","max_attempts":2}}
```

**dispute 工件**（卷宗 id=`disputes`，body `{items:[...]}`）：
`{id, kind: topic_duplicate|critique_loop|gate_repeat, topic, parties, evidence, status: open|resolved|failed, attempts, created_beat, resolution:{by, decision_id, choice, rationale}}`。只由 `helix/arbiter.py` 写入，角色不能直接改。

**beat 结构增量**（向后兼容）：`{beat, trigger:{agent,message_id,kind}|null, lanes:[...]}`；lane 增加 `challenged_by`、`dispute_id` 可选字段。

## 分阶段实施（每阶段结束必须可跑绿）

### P0 基线
跑一遍 `py -3 -m pytest -q` 与 `py -3 -m helix run` / `--scenario tab`，记录现有节拍数、critique 条数、验收状态，作为回归基线。不改代码。

### P1 调度内核骨架（零行为变化）
- 新增 `helix/scheduler.py`：`plan(engine) -> list[lane_plan]`，先按现有 `policy.next_action` 生成决策，未派发角色补 idle lane；`engine.beat()` 改调它；`tick_code_rev` 改为每拍开始快照一次。
- 改动：`helix/engine.py`、新增 `helix/scheduler.py`。
- 验证：`py -3 -m pytest -q`；`py -3 -m helix run --scenario harbor`。
- 回滚：恢复 `beat()` 内原循环。

### P2 策略与动作收敛
- 已落地：`helix/strategies/recorded.py` 是唯一的通用录制策略；港记迁到 `scenarios/harbor/record.json`，`scenarios/harbor/policy.py` 已删除；`scripted_harbor/scripted_tab` 已删除；`helix/policies.py` 只返回 recorded。
- 已落地：门禁由场景 `gate` 段声明 `requires/predicates`，内核 `helix/gate.py` 只保留谓词库与默认回退。
- 已落地：`helix/replay.py` 可把运行存成快照，校验因果并比较两次运行的指纹。
- 已落地：调度台按 `state.agents` 的 order 渲染任意名单，新增“任务”页展示任务包与门禁。
- 新增 `helix/actions.py`：收编 `skillbook.py` 与 `menu_exec.py` 的重复实现（answer / specify / implement-delegate / write_tests / run_tests / settle-report）。
- `skillbook.REGISTRY` 保留同名 entry，内部转调 actions；`menu_exec` 变薄适配。
- 验证：pytest + 两个场景 CLI；重点 `test_tab.py`。
- 回滚：旧文件保留，开关切回。

### P3 正确性修复（独立小改，可单独上线）
- `gate.evaluate_gate(..., questions=None)` 改为 keyword-only 默认参数（`test_gate` 用位置参数）；只把"被需求引用且未 resolved 的问题"计入阻塞。
- `Engine.new_message` 校验 `clarify_reply.payload.decision_ids ⊆ run.decisions`。
- live 验收：`_settle_tests` 通过时必须存在 `code` 工件且 `src/` 文件存在，否则 refuse。
- `test.run` 走 `_check_path`；`agents/verifier/tools.json` 给 `test.run` 加 `"path_prefix":"tests/"`。
- 验证：pytest，重点 `test_gate` / `test_live_finish` / `test_loops`。

### P4 L2 协作与仲裁
- `helix/arbiter.py`：检测三类冲突、生成/关闭 dispute、执行裁决回写。
- `loop`/`actions`：critique 归因改为查 `collaboration.critique_attribution`；超出 `challenge_quota` 或 `critique_round_limit` → 生成 dispute 并暂停该边。
- `scenarios/harbor/scenario.json`、`scenarios/tab/scenario.json` 增加 `collaboration` 段；默认 harbor 值设为"允许 gate→architect、prd→analyst，配额如上限"。
- `server.py` 新增 `POST /api/runs/{id}/arbitrate`；`public_state()` 增加 `disputes` 与 `queue`（仲裁待办）。
- 验证：pytest + 新场景手测；`harbor` 仍应只有 1 条 critique 到 implementer（默认归因未变）。

### P5 调度台同步
- `web/app.js`：`renderSpine()` 的待处理区改用 `state.queue`；`renderTranscript()` 的 beat-head 显示 `beat.trigger`，lane 卡显示 `challenged_by` 与 dispute 徽标；`renderInspector()` 增加"仲裁" tab，复用 `renderPending()` 的表单模式，POST `/api/runs/{id}/arbitrate`。
- `web/styles.css`：只加驳回归/仲裁徽标样式，不改现有类。
- 验证：`py -3 -m helix serve`，逐步跑到一次仲裁并验收。

### P6 场景、测试与文档
- 新增 `tests/test_scheduler.py`（lane 形状/顺序、idle 补位、paused conductor、beat.trigger）。
- 新增 `tests/test_collab.py`：gate→architect 打回、修订后重过门禁并验收；challenge 超限生成 dispute；`/arbitrate` 后流程继续。
- 扩充 `tests/test_gate.py`（未决问题挡门禁）、`tests/test_live.py`（伪造裁决编号被拒、无源码不得验收）。
- 改写 README 的定位段：从"从需求澄清走到验收的运行时"改为"可仲裁的多角色协作运行时"，并明确仍不是 L3/通用平台。
- 验证：全量 pytest；三个入口（harbor / tab / live 假模型）各跑一遍。

## 仲裁语义

**算冲突**：同一 topic 出现两个裁决；同一对角色 critique 往返超过 `critique_round_limit`；门禁同一错误连续重复超过阈值。

**谁裁**：页面人工裁决优先；无人处理时按 `rule_fallback` 用规则兜底（已入卷裁决优先 > 改动面更小 > 更早 rev）。conductor 只签名，不持 `decision.record`、不直接改卷宗，写入由 Engine 完成。

**回到流程**：口径类冲突写 decision 并按 `critique_attribution` 唤醒 owner；实现类冲突向 owner 发 `task`（`payload.arbitrated=true`），不发 critique，并重置该边 challenge 计数。

**防死循环**：每个 topic 至多 1 份 dispute、2 次裁决；超限置 `status=failed`、`reason="仲裁未收敛"`；dispute 不占 repairs 配额；harbor/tab 既有失败路径（第二轮修复直接 failed）不拦截。

## 受影响的文件

- 内核：`helix/engine.py`、`helix/loop.py`、`helix/policies.py`、`helix/strategies/recorded.py`、`helix/skillbook.py`、`helix/menu_exec.py`、`helix/live.py`
- 新增：`helix/scheduler.py`、`helix/actions.py`、`helix/arbiter.py`、`helix/strategies/*.py`
- 协议与工具：`helix/protocol.py`、`helix/toolbox.py`、`helix/gate.py`、`helix/server.py`
- 配置：`scenarios/*/scenario.json`、`agents/verifier/tools.json`
- 前端：`web/app.js`、`web/styles.css`
- 测试与文档：`tests/test_scheduler.py`、`tests/test_collab.py`、`tests/test_gate.py`、`tests/test_live.py`、`README.md`

## 验证

```bash
py -3 -m pytest -q
py -3 -m helix run --scenario harbor      # 无模型可跑，仍应 accepted
py -3 -m helix run --scenario tab         # 菜单场回归
py -3 -m helix serve                      # 逐步跑到一次打回与一次仲裁
```

端到端手测脚本：harbor 开一场 → 逐步到门禁 → 在页面上把某条需求口径改错触发架构师打回（或关闭 collaboration 段验证旧行为）→ 仲裁 → 跑到验收。

## 风险与不做

- **拍首快照会让移交后移一拍**：harbor/tab 需确认仍在 `max_beats` 内；live 因恒 ready 不受影响。
- **lane 下标与顺序是测试契约**：上场顺序来自 `agents/*/AGENT.md` 的 `order`，`scheduler.order(engine)` 输出；只把"派发"与"排序"解耦，测试改为断言 `order(engine)`。
- **critique 泛化会破旧断言**：负责人从当前交接信的发送方（或 `code` 的产出者）推导；`harbor` 仍只发 1 条 critique 到 implementer。
- **门禁若检查孤儿问题会卡死**：只查被需求引用的未决问题。
- 不做：动态组队、多模型路由、线程级真并发、市场式竞标。

## 当前实现：通用内核（已完成）

- `helix/participants.py`：参与者注册。上场顺序取 `AGENT.md.order`，决策方式取 `decider`，暂停目标取 `pause_target`；`consumers_of` / `producers_of` / `tool_holders` 供能力路由。
- `helix/bus.py`：`MessageBus` 继承信箱，提供 `pending`、`pending_ids`、`causal`（沿 `caused_by` 回溯因果链）。
- `helix/task.py`：任务包与 `evaluate_contract`；门禁可核对任务包自己的 `requires` / `checks`，不再绑死 prd/spec/adr。
- `helix/policies.py`：策略插件选择。`scripted` 角色走脚本策略，其余角色由场景选择的插件决定；live 里交给模型。
- `helix/scheduler.py`：删除 `BEAT_ORDER`；`order(engine)` 来自参与者声明，`dispatch(engine)` 由策略与信箱驱动，被暂停的角色仍 tick 一拍留痕。
- `helix/loop.py`：暂停集合 `engine.paused_agents` 取代 `conductor_paused` 的硬编码；live 只把 `decider=model` 的角色交给模型。
- `helix/actions.py`：答复回到请示方，方案移交按 `consumes("spec")` 广播，复核负责人按当前交接方或 `code` 产出者推导，验收修复数按全量 scratch 汇总。
- `helix/arbiter.py`：删除 `KIND_TO_ATTRIBUTION` 与 `critique_attribution`；冲突卷宗记录 `owner`，裁决按 `owner` 回写并重置相关配额。
- `helix/live.py`：页面答复按请示信的 `to → from` 通用回信，不再写死分析师。
- `scenarios/*/scenario.json` 的 `collaboration` 段删除归因表，只保留配额、往返上限与仲裁开关。
- 场景用 `agents` 声明参战名单，团队隔离；`auditor` 只在签到场出现。
- `helix/task.py` 的 `requires/checks` 在验收时逐条核对；签到场用 `tasks` 声明验收契约，缺工件即不算完成。
