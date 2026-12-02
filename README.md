# 弦枢 Helix

> 严格多 Agent 的研发运行时：角色、上场顺序、工具权限和工件能力都由 `agents/` 下的声明决定；角色之间只走 A2A/1 信封，移交按 `consumes` 路由，冲突按场景配置进仲裁。

`Python 3.13` · `FastAPI` · `pytest 128 passed` · 调度台无前端构建

- **声明式角色**：加一个参与者只需要 `agents/<id>/` 下的 AGENT.md、tools.json 和技能。
- **两种推进**：录制场景离线可复现；新委托走真模型，每拍自己选动作。
- **可续跑**：每场 `workspace/<run>/run.db` 保存完整状态，`helix resume <run_id>` 从库里恢复。
- **有登录**：账号密码 + HS256 JWT，调度台和 `/api/*` 默认要登录。
- **有队列**：单 worker 串行推进，每场一把锁；可以提交后立即返回，前端轮询状态。
- **有沙箱**：代码写入限制在运行目录，测试和编码代理走受控子进程，带超时、环境清洗和输出上限。
- **有监控**：模型调用有限重试，`/metrics` 输出令牌、耗时、成本和重试，`/healthz` 给存活状态。
- **可部署**：Dockerfile、Compose（Caddy TLS + Prometheus）和 GitHub Actions，镜像构建产物进 CI artifact。
- **有租户边界**：每场运行带 owner，API 只返回本账号的运行；有每账号运行数/并发配额和用户/IP 限流。
- **有治理和评测**：门禁、验收、仲裁、预算、外部断言都在同一条内核上跑。

---

## 架构

### 系统组件

```mermaid
flowchart TB
    subgraph Entry["入口"]
        CLI["CLI<br/>run · live · eval · graph · dispute"]
        API["FastAPI<br/>JWT 鉴权<br/>serve :8765"]
        WEB["调度台<br/>登录 + 原生 JS"]
        QUEUE["RunQueue<br/>单 worker + 每 run 锁"]
    end

    subgraph Kernel["Helix 内核（单进程）"]
        ENG["Engine<br/>节拍循环"]
        SCH["Scheduler<br/>order / dispatch / idle_lane"]
        POL["Policies<br/>谁在这一拍醒来"]
        BUS["MessageBus<br/>A2A/1 信箱"]
        ART["ArtifactStore<br/>卷宗与版本"]
        GATE["Gate<br/>门禁"]
        ARB["Arbiter<br/>冲突裁决"]
    end

    subgraph Team["agents/ 声明式参与者"]
        AN["analyst<br/>需求"]
        AR["architect<br/>方案 / ADR"]
        IM["implementer<br/>src/"]
        VE["verifier<br/>tests/"]
        AU["auditor<br/>streak 场景"]
    end

    subgraph Out["外部与落盘"]
        LLM["OpenAI 兼容模型"]
        COD["外部编码代理<br/>受控子进程"]
        SANDBOX["sandbox.py<br/>cwd / env / timeout / output"]
        SNAP["workspace/run-id/<br/>run.json + run.db"]
    end

    CLI --> ENG
    API --> ENG
    API --> QUEUE
    QUEUE --> ENG
    WEB --> API
    ENG --> SCH
    ENG --> POL
    ENG --> BUS
    ENG --> ART
    ENG --> GATE
    ENG --> ARB
    ENG --> SANDBOX
    SANDBOX --> COD

    BUS --> AN
    BUS --> AR
    BUS --> IM
    BUS --> VE
    BUS --> AU
    AN --> BUS
    AR --> BUS
    IM --> BUS
    VE --> BUS

    ART --> AN
    ART --> AR
    ART --> IM
    ART --> VE
    AN --> ART
    AR --> ART
    IM --> ART
    VE --> ART

    AN --> LLM
    AR --> LLM
    IM --> LLM
    VE --> LLM
    IM --> COD
    IM --> SNAP
```

内核只有一份事实源：`Engine`。CLI、HTTP、LangGraph 图都只是它的不同入口，拍数和每拍动作必须一致。

### 一拍怎么走

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler
    participant E as Engine
    participant A as 本拍醒来的角色
    participant M as MessageBus
    participant F as ArtifactStore

    E->>S: begin_beat
    S->>E: 按 order 排出本拍顺序
    loop 每个角色
        E->>A: tick_in_beat
        A->>M: 读信 / 发 A2A 信封
        A->>F: publish / patch 工件
        A-->>E: trace + 下一拍提示
    end
    E->>S: end_beat
    alt accepted / failed
        S-->>E: 结束
    else 未验收
        S-->>E: 开下一拍
    end
```

同一拍不是多线程：每个角色按 `order` 依次走一步，动作带同一个节拍号。

### 目录

```text
helix/            内核：engine, scheduler, policies, bus, protocol, gate, artifacts, persistence, auth, sandbox, worker, metrics, logs, arbiter
agents/           角色声明：AGENT.md + tools.json + skills/ + knowledge/
scenarios/        录制场景：harbor, tab, streak, dispute
evals/            固定委托 + 外部断言
web/              调度台（原生 HTML/CSS/JS，无构建）
tests/            pytest
deploy/           Caddyfile、Prometheus 配置
workspace/        运行快照与评测明细（gitignore）
```

---

## 快速开始

```bash
py -3 -m pip install -r requirements.txt
py -3 -m pytest                     # 128 passed

py -3 -m helix run                  # 港记，录制步骤
py -3 -m helix run --scenario tab   # 分账
py -3 -m helix run --scenario streak
py -3 -m helix graph --scenario harbor
py -3 -m helix dispute              # 冲突 → 裁决 → 修复 → 验收
py -3 -m helix resume cli-harbor    # 从 run.db 续跑
py -3 -m helix serve                # 调度台 http://127.0.0.1:8765
```

调度台第一次打开先注册；账号存在 `workspace/helix.db`，不会进 Git。

接真实模型（PowerShell）：

```powershell
Copy-Item .env.example .env
# 编辑 .env：HELIX_MODEL_BASE_URL / HELIX_MODEL_API_KEY / HELIX_MODEL_NAME
py -3 -m helix doctor
py -3 -m helix live --brief "写一个 greet(name)，返回「你好，」加名字。"
```

`.env` 已被 `.gitignore` 忽略。默认配置对应 DeepSeek：`deepseek-chat @ https://api.deepseek.com/v1`。

---

## 命令

| 命令 | 调用模型 | 用途 |
|---|---|---|
| `helix run` | 否 | 三场录制场景，回归基线和演示 |
| `helix graph` | 否 | 同一场景走 LangGraph `StateGraph`，与直接调引擎逐拍一致 |
| `helix dispute` | 否 | 冲突、人工裁决、修复、验收的完整链路 |
| `helix live` | 是 | 新委托，模型每拍自己选一个动作 |
| `helix eval` | 是 | 重复跑固定委托，记录过程结果和外部断言 |
| `helix resume` | 视状态 | 从 `run.db` 恢复一场运行，默认继续跑到验收 |
| `helix serve` | 视委托 | 本地调度台，需要登录 |
| `helix runs` | 否 | 列出已落盘的运行 |

录制场景不是“假装自主”：它们证明机制可复现。真模型路径验证“在权限和协议约束下能不能收敛”。

---

## 角色是声明出来的

| 角色 | 主要产出 | 边界 |
|---|---|---|
| `analyst` | `prd` 需求卷宗 | 唯一能向委托方取口径的角色 |
| `architect` | `spec`、`adr` | 不能调用 `stakeholder.ask`，只能发 clarify |
| `implementer` | `src/` | 不能写 `tests/` |
| `verifier` | `tests/`、`verification` | 可读 `src/` 核对，但只能写 `tests/` |
| `auditor` | 审计意见 | 只在 `streak` 场景加载 |

加一个角色只需要新增目录：

```text
agents/<id>/
├── AGENT.md          # id/name/voice/budget/fetch_cap/order/tools
├── tools.json        # 必须与 AGENT.md 的工具名单一致
├── skills/*.md       # kinds/goals 接什么信，consumes/produces 吃/产哪件工件
└── knowledge/*.md    # 只属于这个角色
```

内核按 `order` 排队、按 `consumes` 路由、按 `produces` 找冲突负责人，不需要改 Python。

---

## A2A 与治理

角色之间只有一种信封：`task`、`handoff`、`clarify`、`clarify_reply`、`critique`、`escalate`、`notice`。每人一个收件箱。

硬规则：

- 工件只能由声明了这项产出的角色发布，越权会被拒绝并回传到下一拍。
- 工具取“技能名单 ∩ 角色名单”的交集；开发写不了 `tests/`，测试写不了 `src/`。
- 同一工具、同一组参数连做三次会被退回；检索和读取被退回三次会本场停用，逼模型换一条路。
- 检索整场最多两次；门禁失败的原因逐条回传，修订后要重新评审。
- 上下文预算和单次读取上限写在 `AGENT.md`；超过 280 刻度的切片不会自动装入。
- 同一组失败在录制场景里会进仲裁，裁决按卷宗记录的负责人回到流程；真模型路径先走复核和修复，不自动仲裁。

---

## 真模型路径

`helix live` 和 `helix eval` 通过 `helix/model_client.py` 调 OpenAI 兼容接口。没配模型时 `live` 直接拒绝开场，不会用假回复往下演。

遇到请示可以逐条回答，也可以预填：

```bash
py -3 -m helix live --brief "..." --max-beats 16 \
  --answer "Q1=保留|保留中文逗号|委托方要求"
```

`--answer` 格式是 `问题编号=选择|口径|理由`，可以写多条。

---

## 评测

每条用例重复 `--runs` 次，记录状态、拍数、耗时、请示数、复核数、读取量。`accepted` 只说明模型自己写的测试通过了，**不等于代码写对了**。

所以每个用例旁边有一份 `oracle`：跑完后另起进程，直接调用 `src/*.py` 里的函数，按固定用例断言。报告里过程通过和外部断言分两列。

```bash
py -3 -m helix eval --suite evals/basic --runs 3 --max-beats 16
py -3 -m helix eval --suite evals/repair --runs 3 --max-beats 16
py -3 -m helix eval --suite evals/basic --only 02-add --runs 3
py -3 -m helix eval --suite evals/basic --runs 2 --relaxed
```

真模型四套评测（2026-12-02，`deepseek-chat`，每项 3 轮，同一批次）：

| 评测集 | 过程通过 | 外部断言 | 说明 |
|---|---|---|---|
| `evals/basic` | 9/9 | 9/9 | 三段简单委托，各 3 轮都到验收 |
| `evals/ambiguous` | 3/3 | 3/3 | 先请示，拿到裁决，再完成 |
| `evals/repair` | 0/3 | 3/3 | 模型在测试失败后反复读同一文件，16 拍耗尽；代码本身是对的 |
| `evals/long` | 2/3 | 3/3 | 长委托两轮到验收，一轮 16 拍耗尽 |

合计过程 14/18，外部断言 18/18。报告：`workspace/evals/20261202-125812.json`、`130111.json`、`130234.json`、`130457.json`。

`repair` 的失败暴露的是提示词缺陷，不是内核问题：`test.run` 失败后提示仍在引导模型先 `code.read`，校验器重复拒绝同一动作后模型卡死。修正 `helix/live.py` 的下一步提示后单项复跑：

| 评测集 | 过程通过 | 外部断言 | 说明 |
|---|---|---|---|
| `evals/repair` | 3/3 | 3/3 | 平均 10.3 拍，报告 `20261202-130817.json` |
| `evals/long` | 1/3 | 3/3 | 成功 5 拍，失败两轮 16 拍；报告 `20261202-131202.json` |

`basic` 和 `ambiguous` 是修改前的结果，没有跟着重跑，因此现在没有一份“修改后四套同批次”的完整数据。明细在 `workspace/evals/<时间>.json`。

`--relaxed` 会关闭工件归属、重复动作退回、检索上限和答复去重，保留门禁和工具名单，用来做对照。最近一次对照（规则修复前，各 2 轮）：

| 配置 | 通过 | 平均拍数 | 重复发布 |
|---|---|---|---|
| 受约束 | 2/8 | 11.3 | 1 |
| 放开 | 5/8 | 7.7 | 9 |

样本不支持“约束提升成功率”，但约束把重复发布从 9 次压到 1 次。规则改过之后这组数字需要重跑。

---

## 调度台与落盘

```bash
py -3 -m helix serve   # http://127.0.0.1:8765
py -3 -m helix runs
```

页面是 `web/index.html`、`web/app.js`、`web/styles.css`，原生 JS，没有构建步骤。每个参战角色一条泳道，同一拍的动作带同一个节拍号；可以逐步，也可以“后台跑完”：提交进队列后页面轮询状态，不占住请求。

每场运行在 `workspace/<run>/` 下写两份状态：

- `run.db`：SQLite 快照，`runs/events/artifacts/decisions` 四张表，拍收尾落盘；`helix resume <run_id>` 和服务端 `GET /api/runs/{id}` 都从这里恢复。
- `run.json`：人看的审计快照，开场写 `ready`，之后每拍覆盖。

`GET /api/runs` 会列出 `workspace/*/run.db` 里的历史运行；服务端重启后，第一次访问某场运行会自动从库载入。

后台推进有两种入口：

- `POST /api/runs` 带 `{"background": true}`，创建后立即入队并返回 `status=queued`。
- `POST /api/runs/{run_id}/enqueue`，把已有运行排进队列。

队列是单进程、单 worker：一次只推进一场，同一场用 `threading.Lock` 防止 worker 和手动 `step/reply` 同时改状态。`helix serve` 启动时会把 `queued` / `running` 的残留运行重新排队。

---

## 鉴权

调度台和 `/api/*` 默认要登录；`/`、`/styles.css`、`/app.js` 和 `/api/auth/*` 公开。

```bash
curl -X POST http://127.0.0.1:8765/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"alice","password":"secret123"}'

curl -X POST http://127.0.0.1:8765/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"alice","password":"secret123"}'

curl -H "Authorization: Bearer <token>" http://127.0.0.1:8765/api/meta
```

- 密码：PBKDF2-HMAC-SHA256，随机盐，12 万轮；数据库里不存明文。
- 令牌：HS256 JWT，默认 24 小时；密钥优先读 `HELIX_JWT_SECRET`，没配就生成 `workspace/.jwt_secret`。
- 账号库：`workspace/helix.db`，可用 `HELIX_AUTH_DB` 改路径。
- 注册是开放的：还没有邀请码、角色和关闭注册的开关；也没有刷新令牌和撤销列表。
- 账号隔离运行：每场运行带 owner，`/api/runs` 只返回本账号的运行；跨账号访问返回 404。
- 配额：`HELIX_MAX_RUNS_PER_USER` 默认 50，`HELIX_MAX_ACTIVE_PER_USER` 默认 2。
- 限流：`HELIX_RATE_LIMIT` 默认每用户 120 次/分钟，`HELIX_AUTH_RATE_LIMIT` 默认每 IP 20 次/分钟；超限返回 429 和 `Retry-After`。

---

## 工具沙箱

代码写入、测试和外部编码代理都经过 `helix/sandbox.py`：

- `code.write/read` 和 `code.delegate` 的路径必须在运行目录内；绝对路径、`..` 和 symlink 逃逸都会被拒绝。
- 子进程不经过 shell，stdin 关闭；测试 60 秒、编码代理 120 秒超时后 kill。超时只 kill 直接子进程，不保证清掉它再派生的进程。
- 环境变量只保留 `PATH`、`TEMP`、`PYTHONPATH` 等白名单；模型密钥和 JWT 密钥不会进入子进程。
- `stdout/stderr` 截断到 64 KiB，避免输出刷爆内存。

它不是容器隔离：同机恶意代码仍可能逃逸，容器级限制留给部署层。

### 可选 Docker 沙箱

默认是进程沙箱。要在执行测试和编码代理时加一层容器隔离：

```powershell
docker build -f Dockerfile.sandbox -t helix-sandbox:latest .
$env:HELIX_SANDBOX_ENGINE = "docker"
$env:HELIX_SANDBOX_IMAGE = "helix-sandbox:latest"
py -3 -m helix run
```

- 每个命令一个临时容器：`--network none`、`--cap-drop ALL`、`--security-opt no-new-privileges`、512 MB 内存、1 CPU、128 进程、64 MB `/tmp`。
- 运行目录挂到容器 `/work`，超时会 `docker kill` 再清理。
- 镜像里必须有 `python`、`pytest`；如果外部编码代理需要别的命令，换自己的 `HELIX_SANDBOX_IMAGE`。
- 这需要本机 Docker CLI。Compose 里的 app 镜像没有 Docker CLI；不要把 Docker socket 挂给 app 当作多租户隔离。
- 容器默认以 root 运行，Linux 上可能在挂载目录生成 root-owned 文件；生产要补 `--user` 或独立 runner。
- 外部断言（`helix eval`）仍在宿主清理过环境的进程里执行，不经过 Docker。

---

## 重试、成本与监控

- 模型重试：`HELIX_MODEL_RETRIES` 默认 2（最多 3 次尝试），`HELIX_MODEL_TIMEOUT` 默认 60 秒；只重试 408/409/425/429/5xx 和网络错误，400/401/403 直接失败。
- `/metrics`：Prometheus 文本，包含调用数、错误、重试、prompt/completion/total 令牌、累计耗时和估算成本。
- `/healthz`：模型是否配置、队列 active/queued、内存里载入的运行数。
- 成本：`HELIX_MODEL_PRICE_INPUT` / `HELIX_MODEL_PRICE_OUTPUT` 是每 100 万 token 的美元单价；不配置就按 0 计。
- 日志：`helix serve` 输出一行一个 JSON；`HELIX_LOG_LEVEL` 控制级别。
- `/metrics` 和 `/healthz` 不鉴权，也不包含密钥或委托正文；指标是进程内计数，重启清零。

---

## Docker 部署

先准备 `.env`（Compose 会自动读取它做变量替换，不会把密钥打进镜像）：

```bash
cp .env.example .env
# 填 HELIX_MODEL_BASE_URL / HELIX_MODEL_API_KEY / HELIX_MODEL_NAME
docker compose up --build -d
```

- 调度台：`https://localhost`。Caddy 用 `tls internal` 生成本地 CA，浏览器首次会提示不受信任；生产换成真实域名和证书。
- Prometheus：`http://localhost:9090`，抓取 `app:8765/metrics`，数据在 `prometheus-data` 卷里。
- 运行数据：`helix-workspace` 卷，容器重建不丢 `run.db` 和账号库。
- 日志：`docker compose logs -f app`，一行一个 JSON。
- 停止：`docker compose down`；要连数据一起删用 `docker compose down -v`。

应用在容器内监听 `0.0.0.0:8765`，只对 Compose 网络暴露；公网入口是 Caddy 的 80/443。

CI 在 [.github/workflows/ci.yml](.github/workflows/ci.yml)：安装依赖、跑 `pytest`、构建 `helix:ci` 镜像，并把 `docker save` 的镜像包上传成 artifact。

---

## 边界

- 单进程单 worker：有账号密码 + JWT、内存队列和每 run 锁；没有多租户配额、分布式 worker 和跨进程锁。
- `run.db` 保存拍收尾的完整状态，进程崩溃后从上一拍恢复；LangGraph 的 `MemorySaver` 仍只在进程内有效。
- 有受控子进程沙箱：cwd 限制、超时、环境白名单、输出上限；可选 Docker 沙箱，但需要 Docker socket/CLI，仍不是面向不可信多租户的安全边界。
- 有 Docker/Compose/CI；指标是进程内计数，Prometheus 负责持久化，但没有告警、多实例聚合和自动伸缩。
- 有多账号运行隔离、配额和限流；注册仍开放，没有角色/邀请码，配额是单进程计数。
- 不是通用 SWE Agent：真模型只在四类小样本委托上验证过，失败轮次仍存在。

---

## 开发注意

`agents/implementer/skills/draft.md` 里的 `release_on_settle` 是港记的回归开关：测试假定初稿不会释放库容。改它之前先确认测试和场景预期，改完改回去。
