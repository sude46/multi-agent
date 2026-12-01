const $ = (id) => document.getElementById(id);
let meta = null;
let state = null;
let selected = null;
let tab = "pack";
let busy = false;
let playing = false;

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

async function boot() {
  meta = await (await fetch("/api/meta")).json();
  renderLetter();
  renderActions();
}

function renderActions() {
  const running = state && state.status === "running";
  const ended = state && (state.status === "accepted" || state.status === "failed");
  const buttons = [];
  if (!state) buttons.push(`<button class="primary" id="start">开始运行</button>`);
  else {
    buttons.push(`<button id="step" ${busy || ended ? "disabled" : ""}>逐步</button>`);
    buttons.push(`<button id="play" ${busy || ended ? "disabled" : ""}>${playing ? "停止" : "一次跑完"}</button>`);
    buttons.push(`<button id="reset">重新开始</button>`);
  }
  $("actions").innerHTML = buttons.join("");
  $("start")?.addEventListener("click", startRun);
  $("step")?.addEventListener("click", () => stepOnce());
  $("play")?.addEventListener("click", togglePlay);
  $("reset")?.addEventListener("click", () => { playing = false; state = null; selected = null; $("board").hidden = true; renderLetter(); renderActions(); $("runmeta").textContent = "港记还没有开场"; });
}

function renderLetter() {
  const scenario = meta.scenario;
  $("letter").hidden = Boolean(state);
  $("letter").innerHTML = `
    <article class="letter">
      <div class="kicker">${esc(scenario.name)} · ${esc(scenario.tagline)}</div>
      <h2>北港渔协的委托</h2>
      ${esc(scenario.brief)}
    </article>`;
}

async function startRun() {
  busy = true;
  renderActions();
  state = await (await fetch("/api/runs", { method: "POST" })).json();
  busy = false;
  $("letter").hidden = true;
  $("board").hidden = false;
  render();
}

async function stepOnce() {
  if (!state || busy) return;
  busy = true;
  renderActions();
  const next = await (await fetch(`/api/runs/${state.id}/step`, { method: "POST" })).json();
  state = next;
  if (next.handled_id) selected = next.handled_id;
  busy = false;
  render();
  return next;
}

async function togglePlay() {
  if (playing) { playing = false; renderActions(); return; }
  playing = true;
  renderActions();
  while (playing) {
    const next = await stepOnce();
    if (!next || !next.stepped) break;
    await new Promise((resolve) => setTimeout(resolve, 240));
  }
  playing = false;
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

const LANES = ["analyst", "architect", "verifier", "implementer"];

function renderSpine() {
  const seen = new Set(state.stage_log);
  const inboxes = state.inboxes || {};
  const queue = ["conductor", ...LANES].map((id) => {
    const waiting = inboxes[id] || [];
    const lines = waiting.map((item) => `${esc(state.labels[item.kind] || item.kind)} ${esc(item.intent)}`).join("<br>");
    return `<div class="who">${esc(who(id))} · ${waiting.length}</div>${lines}`;
  }).join("<br>");
  $("spine").innerHTML = state.stages.map((item) => {
    const cls = item.id === state.stage ? "on" : seen.has(item.id) ? "seen" : "";
    return `<div class="stage ${cls}"><i></i><span>${esc(item.label)}</span></div>`;
  }).join("") + `<div class="queue"><strong>待处理</strong>${queue}</div>`;
}

function renderTranscript() {
  const bits = [];
  if (state.reason) bits.push(`<div class="banner">${esc(state.reason)}</div>`);
  for (const beat of state.beats || []) {
    const lanes = Object.fromEntries(beat.lanes.map((lane) => [lane.agent, lane]));
    const together = lanes.verifier && lanes.implementer
      && lanes.verifier.action !== "idle" && lanes.implementer.action !== "idle";
    const conductor = lanes.conductor;
    const cards = LANES.map((id) => {
      const lane = lanes[id];
      if (!lane) return "";
      const active = lane.action !== "idle";
      const cls = [active ? "act" : "idle", together && active && (id === "verifier" || id === "implementer") ? "together" : "", lane.focus === selected ? "selected" : ""].filter(Boolean).join(" ");
      return `<article class="lane ${cls}" data-id="${esc(lane.focus || "")}">
        <span class="who">${esc(who(id))}</span>
        <strong>第 ${beat.beat} 拍 · ${esc(active ? lane.action : "空转")}</strong>
        <p>${esc(lane.because || "")}</p>
      </article>`;
    }).join("");
    bits.push(`<section class="beat">
      <div class="beat-head"><h2>第 ${beat.beat} 拍</h2><span>${conductor ? esc(who("conductor")) + " · " + esc(conductor.action === "idle" ? conductor.because : conductor.action) : ""}</span></div>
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
    ["roles", "角色"],
  ];
  const item = currentItem();
  $("inspector").innerHTML = `
    <div class="tabs">${tabs.map(([id, label]) => `<button class="${tab === id ? "on" : ""}" data-tab="${id}">${label}</button>`).join("")}</div>
    <div class="panel">${tab === "pack" ? renderPack(item) : tab === "arts" ? renderArts() : renderRoles()}</div>`;
  document.querySelectorAll("[data-tab]").forEach((node) => {
    node.addEventListener("click", () => { tab = node.dataset.tab; renderInspector(); });
  });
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

function renderRoles() {
  return meta.agents.map((agent) => `
    <article class="agent-card">
      <h3>${esc(agent.name)}</h3>
      <p>${esc(agent.voice)}</p>
      <p class="meta">额度 ${agent.budget} · 单次读取 ${agent.fetch_cap}</p>
      ${agent.tools.map((tool) => `<div class="tool">${esc(tool.name)}${tool.path_prefix ? " · " + esc(tool.path_prefix) : ""}</div>`).join("")}
      <details><summary>AGENT.md</summary><pre>${esc(agent.agent_md)}</pre></details>
      ${agent.skills.map((skill) => `<details><summary>技能 ${esc(skill.id)}</summary><pre>${esc(skill.body)}</pre></details>`).join("")}
      ${agent.knowledge.map((doc) => `<details><summary>知识 ${esc(doc.title)}</summary><pre>${esc(doc.body)}</pre></details>`).join("")}
      ${agent.private_resource ? `<details><summary>${esc(agent.private_resource.title)}</summary><p>${esc(agent.private_resource.note)}</p><pre>${esc(JSON.stringify(agent.private_resource.body, null, 2))}</pre></details>` : ""}
    </article>`).join("");
}

boot();
