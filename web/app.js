const $ = (id) => document.getElementById(id);
let meta = null;
let state = null;
let selected = null;
let tab = "pack";
let busy = false;
let playing = false;
let token = localStorage.getItem("helix_token") || "";

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

function showAuth(message = "") {
  $("auth").hidden = false;
  $("auth-error").textContent = message;
}

function hideAuth() {
  $("auth").hidden = true;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    token = "";
    localStorage.removeItem("helix_token");
    state = null;
    showAuth("登录已过期，请重新登录");
  }
  return response;
}

async function boot() {
  if (!token) { showAuth(); return; }
  const response = await api("/api/meta");
  if (!response.ok) {
    if (response.status !== 401) showAuth("读取场景失败，请重新登录");
    return;
  }
  meta = await response.json();
  hideAuth();
  $("logout").hidden = false;
  renderLetter();
  renderActions();
}

function renderActions() {
  const active = state && (state.status === "queued" || state.status === "running");
  const ended = state && (state.status === "accepted" || state.status === "failed");
  const buttons = [];
  if (!state) buttons.push(`<button class="primary" id="start">开始运行</button>`);
  else {
    buttons.push(`<button id="step" ${busy || ended || active ? "disabled" : ""}>逐步</button>`);
    buttons.push(`<button id="play" ${busy || ended || active ? "disabled" : ""}>${active ? "后台推进中" : "后台跑完"}</button>`);
    buttons.push(`<button id="reset">重新开始</button>`);
  }
  $("actions").innerHTML = buttons.join("");
  $("start")?.addEventListener("click", startRun);
  $("step")?.addEventListener("click", () => stepOnce());
  $("play")?.addEventListener("click", togglePlay);
  $("reset")?.addEventListener("click", () => { playing = false; state = null; selected = null; $("board").hidden = true; renderLetter(); renderActions(); $("runmeta").textContent = "还没有开场"; });
}

function renderLetter() {
  const scenario = meta.scenario;
  const model = meta.model || { configured: false };
  const note = model.configured
    ? `已接 ${model.model}。模型只选下一拍；没设 HELIX_CODER_COMMAND 时，选 code.delegate 会得到明确错误。`
    : "还没配置模型。在运行调度台的环境里设置 HELIX_MODEL_BASE_URL、HELIX_MODEL_API_KEY、HELIX_MODEL_NAME 后再开一场。港记不需要这些。";
  $("letter").hidden = Boolean(state);
  $("letter").innerHTML = `
    <article class="letter">
      <div class="kicker">${esc(scenario.name)} · ${esc(scenario.tagline)}</div>
      <h2>北港渔协的委托</h2>
      ${esc(scenario.brief)}
    </article>
    <article class="letter intake">
      <div class="kicker">新委托</div>
      <h2>换一段还没录过的需求</h2>
      <p>${esc(note)}</p>
      <textarea id="brief" placeholder="只贴委托。不可逆的口径先不要自己定。" ${model.configured ? "" : "disabled"}></textarea>
      <div class="row">
        <button class="primary" id="start-live" ${model.configured ? "" : "disabled"}>交给在场角色</button>
        <span class="live-error" id="live-error"></span>
      </div>
    </article>`;
  $("start-live")?.addEventListener("click", startLive);
}

async function startRun() {
  busy = true;
  renderActions();
  const response = await api("/api/runs", { method: "POST" });
  busy = false;
  if (!response.ok) { renderActions(); return; }
  state = await response.json();
  $("letter").hidden = true;
  $("board").hidden = false;
  render();
}

async function startLive() {
  const brief = $("brief")?.value.trim();
  if (!brief || busy) return;
  busy = true;
  const response = await api("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ brief }),
  });
  const payload = await response.json();
  busy = false;
  if (!response.ok) {
    const error = $("live-error");
    if (error) error.textContent = payload.detail || "开不了场";
    return;
  }
  state = payload;
  $("letter").hidden = true;
  $("board").hidden = false;
  render();
}

async function stepOnce() {
  if (!state || busy) return;
  busy = true;
  renderActions();
  const response = await api(`/api/runs/${state.id}/step`, { method: "POST" });
  if (!response.ok) { busy = false; renderActions(); return null; }
  const next = await response.json();
  state = next;
  if (next.handled_id) selected = next.handled_id;
  busy = false;
  render();
  return next;
}

async function togglePlay() {
  if (!state || busy || playing) return;
  if (state.status === "accepted" || state.status === "failed") return;
  if ((state.pending || []).length) return;
  playing = true;
  renderActions();
  const response = await api(`/api/runs/${state.id}/enqueue`, { method: "POST" });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    playing = false;
    $("runmeta").textContent = payload.detail || "排不进队列";
    renderActions();
    return;
  }
  state = await response.json();
  render();
  await pollRun();
  playing = false;
  renderActions();
}

async function pollRun() {
  while (state && (state.status === "queued" || state.status === "running")) {
    await new Promise((resolve) => setTimeout(resolve, 700));
    const response = await api(`/api/runs/${state.id}`);
    if (!response.ok) break;
    state = await response.json();
    render();
  }
}

function renderPending() {
  return (state.pending || []).map((item) => `
    <form class="reply" data-qid="${esc(item.question_id)}">
      <div class="kicker">待答复 · ${esc(item.question_id)}</div>
      <p>${esc(item.prompt || item.intent)}</p>
      <input name="label" placeholder="一句话口径" />
      <input name="rationale" placeholder="为什么这样定" />
      <div class="row">
        <button class="primary" type="submit">答复</button>
        <span class="live-error"></span>
      </div>
    </form>`).join("");
}

async function sendReply(form) {
  const label = form.label.value.trim();
  const rationale = form.rationale.value.trim();
  const error = form.querySelector(".live-error");
  if (!label || !rationale) {
    if (error) error.textContent = "口径和理由都要写";
    return;
  }
  busy = true;
  const response = await api(`/api/runs/${state.id}/reply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question_id: form.dataset.qid,
      choice: label,
      label,
      rationale,
    }),
  });
  const payload = await response.json();
  busy = false;
  if (!response.ok) {
    if (error) error.textContent = payload.detail || "答复没有收下";
    return;
  }
  state = payload;
  render();
}

function render() {
  renderActions();
  const label = state.stages.find((item) => item.id === state.stage);
  $("runmeta").textContent = `${state.scenario.name} · ${state.id} · ${label ? label.label : "待启"} · ${state.status === "accepted" ? "已验收" : state.status === "failed" ? "中断" : "进行中"}`;
  renderSpine();
  renderTranscript();
  renderInspector();
}

function roster() {
  return [...(state.agents || [])].sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
}

function renderSpine() {
  const seen = new Set(state.stage_log);
  const inboxes = state.inboxes || {};
  const queue = roster().map((agent) => {
    const waiting = inboxes[agent.id] || [];
    const lines = waiting.map((item) => `${esc(state.labels[item.kind] || item.kind)} ${esc(item.intent)}`).join("<br>");
    return `<div class="who">${esc(agent.name || agent.id)} · ${waiting.length}</div>${lines}`;
  }).join("<br>");
  const arb = (state.queue || []).map((item) => `<div class="dispute">待仲裁 ${esc(item.dispute_id)} · ${esc(item.summary)}</div>`).join("");
  $("spine").innerHTML = state.stages.map((item) => {
    const cls = item.id === state.stage ? "on" : seen.has(item.id) ? "seen" : "";
    return `<div class="stage ${cls}"><i></i><span>${esc(item.label)}</span></div>`;
  }).join("") + `<div class="queue"><strong>待处理</strong>${queue}${arb}</div>`;
}

function renderTranscript() {
  const bits = [];
  if (state.reason) bits.push(`<div class="banner">${esc(state.reason)}</div>`);
  if ((state.pending || []).length) bits.push(renderPending());
  for (const beat of state.beats || []) {
    const lanes = Object.fromEntries(beat.lanes.map((lane) => [lane.agent, lane]));
    const activeCount = beat.lanes.filter((lane) => lane.action !== "idle").length;
    const together = activeCount > 1;
    const cards = roster().map((agent) => {
      const id = agent.id;
      const lane = lanes[id];
      if (!lane) return "";
      const active = lane.action !== "idle";
      const title = lane.action === "idle" ? "空转" : lane.action === "refused" ? "拒绝" : lane.action;
      const cls = [active ? "act" : "idle", together && active ? "together" : "", lane.focus === selected ? "selected" : ""].filter(Boolean).join(" ");
      return `<article class="lane ${cls}" data-id="${esc(lane.focus || "")}">
        <span class="who">${esc(who(id))}</span>
        <strong>第 ${beat.beat} 拍 · ${esc(title)}</strong>
        <p>${esc(lane.because || "")}</p>
        ${lane.challenged_by ? `<span class="edge">复核来自 ${esc(who(lane.challenged_by))}</span>` : ""}
        ${lane.dispute_id ? `<span class="edge hot">${esc(lane.dispute_id)}</span>` : ""}
      </article>`;
    }).join("");
    const trigger = beat.trigger
      ? `由 ${esc(who(beat.trigger.agent))} 的${esc(state.labels[beat.trigger.kind] || beat.trigger.kind)}触发`
      : "";
    bits.push(`<section class="beat">
      <div class="beat-head"><h2>第 ${beat.beat} 拍</h2><span>${trigger}</span></div>
      <div class="lanes">${cards}</div>
    </section>`);
  }
  for (const item of state.timeline || []) {
    if (item.type === "notice") bits.push(`<div class="notice">· ${esc(item.message.intent)}</div>`);
  }
  $("transcript").innerHTML = bits.join("") || "<p>还没有节拍。</p>";
  document.querySelectorAll(".lane").forEach((node) => {
    node.addEventListener("click", () => { if (node.dataset.id) { selected = node.dataset.id; render(); } });
  });
  document.querySelectorAll(".reply:not(.arb)").forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      sendReply(form);
    });
  });
}

function who(id) {
  return state.agents.find((item) => item.id === id)?.name || id;
}

function currentItem() {
  const items = state.timeline.filter((item) => item.type === "message" || item.type === "action");
  return items.find((item) => item.id === selected || item.message?.id === selected) || items.at(-1);
}

function renderInspector() {
  const tabs = [
    ["pack", "本回合"],
    ["arts", "卷宗"],
    ["tasks", "任务"],
    ["roles", "角色"],
    ["arb", "仲裁"],
  ];
  const item = currentItem();
  const body = tab === "pack" ? renderPack(item) : tab === "arts" ? renderArts() : tab === "tasks" ? renderTasks() : tab === "arb" ? renderArbitration() : renderRoles();
  $("inspector").innerHTML = `
    <div class="tabs">${tabs.map(([id, label]) => `<button class="${tab === id ? "on" : ""}" data-tab="${id}">${label}</button>`).join("")}</div>
    <div class="panel">${body}</div>`;
  document.querySelectorAll("[data-tab]").forEach((node) => {
    node.addEventListener("click", () => { tab = node.dataset.tab; renderInspector(); });
  });
  bindArbitration();
  bindRolePause();
}

function renderArbitration() {
  const open = (state.disputes || []).filter((item) => item.status === "open");
  if (!open.length) return "<p>没有待裁决的冲突。同一组失败重复出现时会自动转到这里。</p>";
  return open.map((item) => `
    <form class="reply arb" data-dispute="${esc(item.id)}">
      <div class="kicker">待仲裁 · ${esc(item.id)}</div>
      <p>${esc(item.summary)}</p>
      <p class="meta">${esc((item.parties || []).map(who).join(" / "))} · 已裁决 ${item.attempts || 0} 次</p>
      <input name="label" placeholder="一句话口径" />
      <input name="rationale" placeholder="为什么这样定" />
      <div class="row">
        <button class="primary" type="submit">裁决</button>
        <span class="live-error"></span>
      </div>
    </form>`).join("");
}

function bindArbitration() {
  document.querySelectorAll("form.arb").forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      sendArbitrate(form);
    });
  });
}

function bindRolePause() {
  document.querySelectorAll("[data-pause]").forEach((node) => {
    node.addEventListener("click", () => togglePause(node.dataset.pause));
  });
}

async function togglePause(agentId) {
  if (!state || busy) return;
  const paused = !(state.paused_agents || []).includes(agentId);
  busy = true;
  const response = await api(`/api/runs/${state.id}/pause`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agent_id: agentId, paused }),
  });
  const payload = await response.json();
  busy = false;
  if (!response.ok) return;
  state = payload;
  render();
}

async function sendArbitrate(form) {
  const label = form.label.value.trim();
  const rationale = form.rationale.value.trim();
  const error = form.querySelector(".live-error");
  if (!label || !rationale) {
    if (error) error.textContent = "口径和理由都要写";
    return;
  }
  busy = true;
  const response = await api(`/api/runs/${state.id}/arbitrate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      dispute_id: form.dataset.dispute,
      choice: label,
      label,
      rationale,
    }),
  });
  const payload = await response.json();
  busy = false;
  if (!response.ok) {
    if (error) error.textContent = payload.detail || "裁决没有收下";
    return;
  }
  state = payload;
  render();
}

function renderPack(item) {
  if (!item || !item.pack) return "<p>选一拍里的一个角色，看它这一拍带走的上下文。</p>";
  const pack = item.pack;
  const title = item.message ? item.message.intent : (item.action || "空转");
  const ratio = Math.max(0, Math.min(100, Math.round((pack.spent / pack.budget) * 100)));
  const sections = pack.sections.map((section) => `
    <div class="section ${section.included ? "ok" : ""}">
      <div>${esc(section.name)} · ${section.marks} 刻度</div>
      <div class="why">${section.included ? "已装入" : esc(section.reason)}</div>
    </div>`).join("");
  const tools = (item.trace || []).map((trace) => `
    <div class="tool ${trace.ok ? "" : "bad"}">${esc(trace.tool)} ${trace.ok ? "通过" : esc(trace.summary.error || "未通过")}</div>`).join("");
  return `
    <h3>${esc(title)}</h3>
    <div class="meta">上下文 ${pack.spent} / ${pack.budget} · 单次读取上限 ${pack.fetch_cap}</div>
    <div class="meter"><span style="width:${ratio}%"></span></div>
    <h3>裁决 ${pack.decisions.length}</h3>
    ${pack.decisions.map((item) => `<div class="req"><span class="chip">${esc(item.id)}</span> ${esc(item.label)}</div>`).join("") || "<p>还没有裁决。</p>"}
    <h3>切片</h3>
    ${sections || "<p>没有切片。</p>"}
    ${pack.digest ? `<h3>更早的信已压成摘要</h3><pre>${esc(pack.digest)}</pre>` : ""}
    <h3>这一回合的工具</h3>
    ${tools || "<p>没有调用工具。</p>"}`;
}

function renderArts() {
  return state.artifacts.map((art) => {
    const body = art.body || {};
    let inner = "";
    if (Array.isArray(body.requirements)) {
      inner = body.requirements.map((req) => `<div class="req"><span class="chip">${esc(req.id)} ${esc(req.status)}</span> ${esc(req.title)}<div>${esc(req.policy || req.acceptance)}</div></div>`).join("");
    } else if (typeof body.source === "string") {
      inner = `<pre>${esc(body.source)}</pre>`;
    } else if (typeof body.text === "string") {
      inner = `<pre>${esc(body.text)}</pre>`;
    } else {
      inner = `<pre>${esc(JSON.stringify(body, null, 2))}</pre>`;
    }
    return `<details><summary>${esc(art.title)} · 修订 ${art.rev}</summary>${inner}</details>`;
  }).join("") || "<p>卷宗还是空的。</p>";
}

function renderTasks() {
  const tasks = state.tasks || [];
  const gate = state.gate;
  const gateBlock = gate
    ? `<h3>门禁</h3><p class="meta">需要工件：${esc((gate.requires || []).join("、") || "无")}</p>${(gate.predicates || []).map((name) => `<div class="tool">${esc(name)}</div>`).join("")}`
    : "<h3>门禁</h3><p>这个场景没有声明门禁，走内核默认回退。</p>";
  const list = tasks.map((task) => `
    <article class="agent-card">
      <h3>${esc(task.id)}</h3>
      <p>${esc(task.goal || "")}</p>
      <p class="meta">需要工件：${esc((task.requires || []).join("、") || "无")}</p>
      ${(task.checks || []).map((check) => `<div class="tool">${esc(check.kind)} · ${esc(check.id || "")}${check.slice ? " · " + esc(check.slice) : ""}</div>`).join("")}
    </article>`).join("");
  return `<h3>任务包 ${tasks.length}</h3>${list || "<p>这个场景没有声明任务包。</p>"}${gateBlock}`;
}

function renderRoles() {
  const details = new Map((meta.agents || []).map((agent) => [agent.id, agent]));
  return roster().map((agent) => {
    const full = details.get(agent.id) || {};
    const tools = full.tools || [];
    const skills = full.skills || [];
    const knowledge = full.knowledge || [];
    const paused = (state.paused_agents || []).includes(agent.id);
    return `<article class="agent-card">
      <h3>${esc(agent.name || full.name || agent.id)}</h3>
      <p>${esc(agent.voice || full.voice || "")}</p>
      <p class="meta">第 ${agent.order} 位 · ${esc(agent.decider)}${agent.pause_target ? " · 可暂停" : ""} · 额度 ${agent.budget} · 单次读取 ${agent.fetch_cap}</p>
      <div class="row"><button class="pause ${paused ? "on" : ""}" data-pause="${esc(agent.id)}">${paused ? "继续" : "暂停"}</button><span class="meta">${paused ? "已暂停" : ""}</span></div>
      ${tools.map((tool) => `<div class="tool">${esc(tool.name)}${tool.path_prefix ? " · " + esc(tool.path_prefix) : ""}</div>`).join("")}
      ${full.agent_md ? `<details><summary>AGENT.md</summary><pre>${esc(full.agent_md)}</pre></details>` : ""}
      ${skills.map((skill) => `<details><summary>技能 ${esc(skill.id)}</summary><pre>${esc(skill.body)}</pre></details>`).join("")}
      ${knowledge.map((doc) => `<details><summary>知识 ${esc(doc.title)}</summary><pre>${esc(doc.body)}</pre></details>`).join("")}
      ${full.private_resource ? `<details><summary>${esc(full.private_resource.title)}</summary><p>${esc(full.private_resource.note)}</p><pre>${esc(JSON.stringify(full.private_resource.body, null, 2))}</pre></details>` : ""}
    </article>`;
  }).join("") || "<p>这个场景没有参战角色。</p>";
}

async function submitAuth(mode) {
  const username = $("auth-user").value.trim();
  const password = $("auth-pass").value;
  const error = $("auth-error");
  error.textContent = "";
  const response = await fetch(`/api/auth/${mode}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  let payload = {};
  try { payload = await response.json(); } catch {}
  if (!response.ok) {
    error.textContent = payload.detail || "登录失败";
    return;
  }
  token = payload.token;
  localStorage.setItem("helix_token", token);
  $("auth-pass").value = "";
  hideAuth();
  $("logout").hidden = false;
  await boot();
}

$("auth-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  submitAuth("login");
});
$("auth-register")?.addEventListener("click", () => submitAuth("register"));
$("logout")?.addEventListener("click", () => {
  token = "";
  localStorage.removeItem("helix_token");
  state = null;
  $("board").hidden = true;
  $("letter").hidden = false;
  $("logout").hidden = true;
  showAuth();
});

boot();
