// Bulkhead GUI — vanilla JS, fully offline. All labels come from strings.js;
// every mutation goes through the sidecar `rpc` command from rpc.js.
import { t } from "./strings.js";
import { rpc, onEvent, isTauri } from "./rpc.js";

const PREFIX = "bh-";
const state = {
  tab: "workspaces",
  devices: [],
  workspaces: null,
  doctor: null,
  logs: [],
  connected: isTauri(),
};

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const svg = (paths) =>
  `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;

const ICONS = {
  workspaces: svg('<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><line x1="6" y1="7" x2="6.01" y2="7"/><line x1="6" y1="17" x2="6.01" y2="17"/>'),
  containers: svg('<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>'),
  logs: svg('<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>'),
  doctor: svg('<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>'),
  refresh: svg('<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>'),
  play: svg('<polygon points="6 3 20 12 6 21 6 3"/>'),
  stop: svg('<rect x="5" y="5" width="14" height="14" rx="2"/>'),
  trash: svg('<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'),
  plus: svg('<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>'),
  shield: svg('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'),
  device: svg('<rect x="5" y="2" width="14" height="20" rx="2" ry="2"/><line x1="12" y1="18" x2="12.01" y2="18"/>'),
};

function logLine(text, cls = "") {
  const time = new Date().toLocaleTimeString();
  state.logs.push({ time, text: String(text), cls });
  if (state.logs.length > 400) state.logs.shift();
  renderLogs();
}

// ---------- data refresh ----------
async function refreshPs() {
  const r = await rpc("ps");
  state.devices = r.devices || [];
  renderWorkspaces();
  renderContainers();
}
async function refreshWs() {
  try { state.workspaces = await rpc("ws.list"); } catch (e) { state.workspaces = null; }
  renderWorkspaces();
}
async function refreshDoctor() {
  try { state.doctor = await rpc("doctor"); } catch (e) { state.doctor = { error: String(e?.message || e) }; }
  renderDoctor();
}
async function refreshAll() {
  try {
    await refreshPs();
    await refreshWs();
    setConn(true);
  } catch (e) {
    setConn(false);
    logLine(`${t("events.rpcError")}: ${e?.message || e}`, "err");
  }
}

function setConn(ok) {
  state.connected = ok;
  const dot = $("#conn-dot"), txt = $("#conn-text");
  if (!dot || !txt) return;
  dot.className = "dot " + (ok ? "ok" : "bad");
  txt.textContent = ok ? t("app.connected") : t("app.disconnected");
}

// ---------- tabs ----------
const TABS = ["workspaces", "containers", "logs", "doctor"];
function renderTabs() {
  const nav = $("#tabs");
  nav.innerHTML = TABS.map((id) =>
    `<button class="tab" role="tab" id="tab-${id}" aria-controls="panel-${id}" aria-selected="${state.tab === id}" data-tab="${id}">${ICONS[id] || ""}<span>${esc(t("tabs." + id))}</span></button>`
  ).join("");
  TABS.forEach((id) => {
    const p = document.getElementById("panel-" + id);
    if (p) p.hidden = state.tab !== id;
  });
  const headingKey = {
    workspaces: "ws.heading",
    containers: "ct.heading",
    logs: "logs.heading",
    doctor: "doctor.heading",
  }[state.tab];
  const descriptionKey = {
    workspaces: "ws.description",
    containers: "ct.description",
    logs: "logs.description",
    doctor: "doctor.description",
  }[state.tab];
  $("#page-title").textContent = t(headingKey);
  $("#page-description").textContent = t(descriptionKey);
  const activeTab = document.getElementById("tab-" + state.tab);
  if (activeTab) document.getElementById("panel-" + state.tab)?.setAttribute("aria-labelledby", activeTab.id);
}
document.addEventListener("click", (e) => {
  const tab = e.target.closest("[data-tab]");
  if (tab) { state.tab = tab.dataset.tab; renderTabs(); }
});

// ---------- workspaces + RAM ----------
function renderWorkspaces() {
  const el = $("#panel-workspaces");
  if (!el) return;
  const lim = state.doctor?.limits;
  const total = lim?.mem_total_mb || 0;
  const avail = lim?.mem_available_mb || 0;
  const usedPct = total ? Math.round(((total - avail) / total) * 100) : 0;
  const warn = lim && !lim.can_start_avd_now;
  const devs = state.devices;
  const ws = state.workspaces;
  const cfgNames = ws?.workspaces || [];
  const wsDetails = ws?.workspace_details || {};
  const avds = ws?.avds || [];
  const configuredAvds = new Set(cfgNames.map((name) => wsDetails[name]?.avd || name));
  const availableAvds = avds.filter((name) => !configuredAvds.has(name));
  const online = new Set((ws?.online || []).filter(([, st]) => st === "device").map(([s]) => s));

  el.innerHTML = `
    <div class="card">
      <h2>${esc(t("ws.ramMeter"))}</h2>
      <div class="row spread">
        <span class="muted">${avail} MB ${esc(t("ws.ramAvailable"))} ${total} MB · ${esc(t("doctor.cores"))} ${lim?.cores ?? "?"} · KVM ${lim?.kvm ? esc(t("app.yes")) : esc(t("app.no"))}</span>
        <span class="pill ${warn ? "stop" : "run"}">${lim?.max_parallel_avds ?? "?"} ${esc(t("ws.maxParallel"))}</span>
      </div>
      <div class="meter ${warn ? "warn" : ""}" style="margin-block:10px"><span style="inline-size:${usedPct}%"></span></div>
      <div class="small">${esc(t("ws.budget"))}: ~${lim?.avd_budget_mb ?? "?"} MB · ${esc(t("ws.reserve"))}: ${lim?.host_reserve_mb ?? "?"} MB · ${warn ? esc(t("ws.canStart")) + ": NO" : esc(t("ws.canStart")) + ": yes"}</div>
    </div>

    <div class="card">
      <div class="row spread"><h2 style="margin:0">${esc(t("ws.devices"))}</h2>
        <button class="ghost" data-act="refresh">${ICONS.refresh}${esc(t("app.refresh"))}</button></div>
      <hr class="sep"/>
      ${devs.length ? `<div class="grid devices">${devs.map(deviceCard).join("")}</div>`
        : `<p class="muted">${esc(t("ws.noDevices"))}</p>`}
    </div>

    <div class="card">
      <h2>${esc(t("ws.configured"))}</h2>
      <hr class="sep"/>
      ${cfgNames.length ? `<ul class="plain">${cfgNames.map((n) => {
        const port = wsDetails[n]?.console_port;
        const up = port != null && online.has("emulator-" + port);
        return `<li class="user-row"><span class="name">${esc(n)}</span>
          <span class="pill ${up ? "run" : ""}">${up ? esc(t("app.online")) : esc(t("app.offline"))}</span>
          <button class="primary" data-act="ws-up" data-name="${esc(n)}">${ICONS.play}${esc(t("ws.up"))}</button>
          <button class="danger" data-act="ws-down" data-name="${esc(n)}">${ICONS.stop}${esc(t("ws.down"))}</button></li>`;
      }).join("")}</ul>` : `<p class="muted">—</p>`}
    </div>

    <div class="card">
      <h2>${esc(t("ws.availableAvds"))}</h2>
      <p class="small">${esc(t("ws.availableAvdsHint"))}</p>
      ${availableAvds.length
        ? `<ul class="plain avd-list">${availableAvds.map((name) => `<li class="user-row avd-row">
            <span class="name">${esc(name)}</span>
            <span class="pill">${esc(t("ws.avdOnDisk"))}</span>
            <button class="primary" data-act="ws-up" data-name="${esc(name)}">${ICONS.play}${esc(t("ws.boot"))}</button>
          </li>`).join("")}</ul>`
        : `<p class="muted">${avds.length ? esc(t("ws.allAvdsConfigured")) : esc(t("ws.noAvds"))}</p>`}
    </div>`;
}

function deviceCard(d) {
  const users = d.users || [];
  const owner = users.find((u) => u.kind === "owner" || String(u.id) === "0");
  const containers = users.filter((u) => u !== owner && String(u.id) !== "0");
  return `<div class="card" style="margin:0">
    <div class="dev-head">
      ${ICONS.device}<strong class="uid">${esc(d.serial)}</strong>
      <span class="pill ${d.state === "device" ? "run" : "stop"}">${esc(d.state)}</span>
      ${owner ? `<span class="pill owner">${esc(t("ct.owner"))} ${esc(owner.name)}</span>` : ""}
    </div>
    <ul class="tree">${containers.length ? containers.map(userRow).join("") : `<li class="muted">${esc(t("ct.empty"))}</li>`}</ul>
  </div>`;
}

function cname(u) { return String(u.name || "").replace(/^bh-/, ""); }

function userRow(u) {
  const c = esc(cname(u));
  const running = !!u.running;
  return `<li class="user">
    <div class="user-row">
      <span class="name">${esc(u.name)}</span>
      <span class="uid">${esc(t("ct.user"))} ${esc(u.id)}</span>
      <span class="pill ${running ? "run" : "stop"}">${running ? esc(t("app.running")) : esc(t("app.stopped"))}</span>
    </div>
    <div class="user-row" style="margin-block-start:6px">
      <input type="text" data-pkg="${c}" placeholder="${esc(t("ct.launchPh"))}" style="min-inline-size:210px">
      <button class="primary" data-act="run" data-c="${c}">${ICONS.play}${esc(t("ct.launch"))}</button>
      <button data-act="stop" data-c="${c}">${ICONS.stop}${esc(t("ct.stop"))}</button>
      <button class="danger" data-act="rm" data-c="${c}">${ICONS.trash}${esc(t("ct.remove"))}</button>
    </div>
    <div class="user-row" style="margin-block-start:6px">
      <input type="text" data-addapp="${c}" placeholder="${esc(t("ct.addAppPh"))}" style="min-inline-size:210px">
      <button data-act="add-app" data-c="${c}">${esc(t("ct.addApp"))}</button>
      <span class="muted">|</span>
      <select data-netsel="${c}">
        <option value="direct">${esc(t("ct.netDirect"))}</option>
        <option value="offline">${esc(t("ct.netOffline"))}</option>
      </select>
      <button data-act="net-apply" data-c="${c}">${ICONS.shield}${esc(t("ct.netApply"))}</button>
      <button class="ghost" data-act="net-verify" data-c="${c}">${ICONS.doctor}${esc(t("ct.netVerify"))}</button>
    </div>
  </li>`;
}

// ---------- containers panel (create form + tree mirror) ----------
function renderContainers() {
  const el = $("#panel-containers");
  if (!el) return;
  const devs = state.devices;
  el.innerHTML = `
    <div class="card">
      <h2>${esc(t("ct.heading"))}</h2>
      <div class="form-inline">
        <input type="text" id="new-cname" placeholder="${esc(t("ct.createPh"))}">
        <select id="new-net">
          <option value="direct">${esc(t("ct.netDirect"))}</option>
          <option value="offline">${esc(t("ct.netOffline"))}</option>
        </select>
        <button class="primary" data-act="create">${ICONS.plus}${esc(t("ct.create"))}</button>
        <button class="ghost" data-act="refresh">${ICONS.refresh}${esc(t("app.refresh"))}</button>
      </div>
      <p class="small" style="margin-block:8px 0">${devs.length ? devs.map((d) => esc(d.serial)).join(", ") : esc(t("ws.noDevices"))}</p>
    </div>
    ${devs.length ? `<div class="grid devices">${devs.map(deviceCard).join("")}</div>`
      : `<div class="card"><p class="muted">${esc(t("ws.noDevices"))}</p></div>`}`;
}

// ---------- logs ----------
function renderLogs() {
  const el = $("#panel-logs");
  if (!el) return;
  el.innerHTML = `
    <div class="card">
      <div class="row spread"><h2 style="margin:0">${esc(t("logs.heading"))}</h2>
        <button class="ghost" data-act="logs-clear">${ICONS.trash}${esc(t("logs.clear"))}</button></div>
    </div>
    <div class="log" id="log-box">${state.logs.map((l) =>
      `<div class="line ${esc(l.cls)}"><span class="muted">${esc(l.time)}</span> ${esc(l.text)}</div>`).join("")}</div>`;
  const box = $("#log-box");
  if (box) box.scrollTop = box.scrollHeight;
}

// ---------- doctor ----------
function renderDoctor() {
  const el = $("#panel-doctor");
  if (!el) return;
  const d = state.doctor;
  el.innerHTML = `
    <div class="card">
      <div class="row spread"><h2 style="margin:0">${esc(t("doctor.heading"))}</h2>
        <button class="primary" data-act="doctor-run">${ICONS.doctor}${esc(t("doctor.run"))}</button></div>
      <hr class="sep"/>
      ${d ? (d.error ? `<p class="err">${esc(d.error)}</p>` : doctorKv(d)) : `<p class="muted">${esc(t("doctor.empty"))}</p>`}
    </div>`;
}
function doctorKv(d) {
  const l = d.limits || {};
  const row = (k, v) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`;
  return `<dl class="kv">
    ${row(t("doctor.androidHome"), d.android_home)}
    ${row(t("doctor.adb"), d.adb || t("app.no"))}
    ${row(t("doctor.emulator"), d.emulator || t("app.no"))}
    ${row(t("doctor.kvm"), l.kvm ? t("app.yes") : t("app.no"))}
    ${row(t("doctor.cores"), l.cores)}
    ${row(t("doctor.ram"), `${l.mem_total_mb} MB (${l.mem_available_mb} free)`)}
    ${row(t("doctor.disk"), `${l.disk_free_gb} GB`)}
    ${row(t("doctor.budget"), `${l.avd_budget_mb} MB`)}
    ${row(t("doctor.reserve"), `${l.host_reserve_mb} MB`)}
    ${row(t("doctor.parallel"), l.max_parallel_avds)}
    ${row(t("doctor.canStart"), l.can_start_avd_now ? t("app.yes") : t("app.no"))}
  </dl>`;
}

// initial panel shells
$("#app-tagline").textContent = t("app.tagline");
$(".nav-label").textContent = t("tabs.group");
renderTabs();
renderWorkspaces();
renderContainers();
renderLogs();
renderDoctor();
onEvent((p) => { if (p?.line) logLine(p.line, p.cls || "ev"); else logLine(JSON.stringify(p), "ev"); });

// ---------- actions ----------
async function act(method, params, okMsg) {
  try {
    const r = await rpc(method, params);
    logLine(okMsg || `${method} ok`, "ok");
    if (r && (r.output || r.iptables_v || r.human)) logLine(r.human || r.output || r.iptables_v, "");
    await refreshAll();
    return r;
  } catch (e) {
    const msg = e?.message || String(e);
    const isTimeout = msg.includes("timed out");
    logLine(isTimeout ? `TIMEOUT: ${msg}` : `${method} -> ${msg}`, "err");
    if (!isTimeout && msg.includes("sidecar")) setConn(false);
    throw e;
  }
}

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-act]");
  if (!b) return;
  const a = b.dataset.act;
  const c = b.dataset.c;
  try {
    if (a === "refresh") { await refreshAll(); logLine(t("app.refresh"), "ok"); }
    else if (a === "tab") { /* handled by tab listener */ }
    else if (a === "logs-clear") { state.logs = []; renderLogs(); }
    else if (a === "doctor-run") { await refreshDoctor(); logLine(t("doctor.run"), "ok"); }
    else if (a === "ws-up") { await act("ws.up", { name: b.dataset.name, visible: true }, `ws up ${b.dataset.name}`); }
    else if (a === "ws-down") { await act("ws.down", { name: b.dataset.name }, `ws down ${b.dataset.name}`); }
    else if (a === "create") {
      const name = $("#new-cname")?.value?.trim();
      const net = $("#new-net")?.value || "direct";
      if (!name) { logLine("create: name required", "err"); return; }
      await act("create", { target: name, net }, `create ${name} (${net})`);
      const inp = $("#new-cname"); if (inp) inp.value = "";
    }
    else if (a === "run") {
      const pkg = document.querySelector(`[data-pkg="${CSS.escape(c)}"]`)?.value?.trim() || "com.android.settings";
      await act("run", { target: c, package: pkg }, `launch ${pkg} in ${c}`);
    }
    else if (a === "stop") { await act("stop", { target: c }, `stop ${c}`); }
    else if (a === "rm") {
      if (!confirm(`Remove container ${c} and its Android user?`)) return;
      await act("rm", { target: c }, `rm ${c}`);
    }
    else if (a === "add-app") {
      const spec = document.querySelector(`[data-addapp="${CSS.escape(c)}"]`)?.value?.trim();
      if (!spec) { logLine("add-app: package/spec required", "err"); return; }
      await act("add-app", { target: c, spec }, `add-app ${c}: ${spec}`);
    }
    else if (a === "net-apply") {
      const prof = document.querySelector(`[data-netsel="${CSS.escape(c)}"]`)?.value || "offline";
      if (prof === "offline") await act("net.apply", { target: c, profile: "offline", confirm: true }, `net offline ${c}`);
      else await act("net.apply", { target: c, profile: "direct", confirm: true }, `net direct ${c} (flush lab rules)`);
    }
    else if (a === "net-verify") { await act("net.verify", { target: c, sibling: null }, `net verify ${c}`); }
  } catch { /* logged in act */ }
});

// boot data
(async () => {
  if (!isTauri()) {
    setConn(false);
    logLine("Not running inside Tauri; start with: npm run tauri dev  (plain browser has no sidecar).", "err");
    return;
  }
  try {
    await refreshAll();
    await refreshDoctor();
    logLine(t("app.connected"), "ok");
  } catch (e) {
    setConn(false);
    logLine(`${t("app.disconnected")}: ${e?.message || e}`, "err");
  }
})();
