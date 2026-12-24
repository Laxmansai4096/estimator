/* Delivery Estimator front end. Vanilla JS; every value rendered from the server goes through esc(). */
"use strict";

const S = {
  token: localStorage.getItem("est_token") || "", user: null, llm: null,
  clients: [], projects: {}, open: {}, view: "empty", cid: null, pid: null,
  st: null, tab: "requirements", sub: "parameters", sel: null, active: null, busy: "", estimate: null, turns: [],
};
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n, d = 1) => (n === null || n === undefined || n === "" || isNaN(n)) ? "-" : Number(n).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x) => `${Math.round((x || 0) * 100)}%`;

// ------------------------------------------------------------------ API
async function api(method, path, body, opts = {}) {
  const init = { method, headers: { Authorization: `Bearer ${S.token}` } };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
  const r = await fetch(path, init);
  if (r.status === 401 && !path.endsWith("/login")) { signOut(); throw new Error("Session expired. Sign in again."); }
  if (opts.blob) { if (!r.ok) throw new Error(`Download failed (${r.status})`); return r.blob(); }
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const d = data && data.detail;
    const msg = Array.isArray(d) ? d.map((x) => `${x.loc?.slice(-1)[0]}: ${x.msg}`).join("; ") : (d || `Request failed (${r.status})`);
    const e = new Error(msg); e.llm = data && data.llm_error; throw e;
  }
  return data;
}
const P = () => `/api/clients/${S.cid}/projects/${S.pid}`;

function toast(msg, bad = false) {
  const t = $("toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : "");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), bad ? 7000 : 3000);
}
async function run(label, fn) {
  S.busy = label; renderMain();
  try { return await fn(); }
  catch (e) { toast(e.message, true); if (e.llm) refreshMe(); }
  finally { S.busy = ""; renderMain(); }
}
const busyHtml = () => S.busy ? `<span class="busy"><span class="spin"></span>${esc(S.busy)}</span>` : "";

async function download(path, filename) {
  try {
    const blob = await api("GET", path, undefined, { blob: true });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  } catch (e) { toast(e.message, true); }
}

function modal(html, onSubmit) {
  $("modal-card").innerHTML = html; $("modal").classList.remove("hidden");
  const f = $("modal-card").querySelector("form");
  const close = () => $("modal").classList.add("hidden");
  $("modal-card").querySelectorAll("[data-close]").forEach((b) => (b.onclick = close));
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    try { await onSubmit(Object.fromEntries(new FormData(f))); close(); } catch (err) { toast(err.message, true); }
  };
  const first = $("modal-card").querySelector("input,textarea"); if (first) first.focus();
}

// ------------------------------------------------------------------ auth
function signOut() {
  if (S.token) fetch("/api/logout", { method: "POST", headers: { Authorization: `Bearer ${S.token}` } }).catch(() => {});
  S.token = ""; localStorage.removeItem("est_token"); showLogin();
}
function showLogin() { $("app").classList.add("hidden"); $("login").classList.remove("hidden"); showLoginFresh(); }
let authMode = "signin";
function setAuthMode(mode, first) {
  authMode = mode; $("login-error").textContent = "";
  document.querySelectorAll(".auth-tab").forEach((b) => b.classList.toggle("active", b.dataset.auth === mode));
  document.querySelectorAll(".only-create").forEach((x) => x.classList.toggle("hidden", mode !== "create"));
  $("login-submit").textContent = mode === "create" ? "Create account ➔" : "Sign in ➔";
  $("login-form").password.autocomplete = mode === "create" ? "new-password" : "current-password";
  $("login-hint").textContent = mode === "create"
    ? (first ? "This is the first account, so it becomes the administrator." : "New accounts are Solutions Architects. You choose your own AI provider after signing in.")
    : "Your projects are private to you and the colleagues you add to a client.";
}
document.querySelectorAll(".auth-tab").forEach((b) => (b.onclick = () => setAuthMode(b.dataset.auth, S.firstAccount)));
async function showLoginFresh() {
  try { S.firstAccount = (await (await fetch("/api/auth/info")).json()).first_account; } catch { S.firstAccount = false; }
  setAuthMode(S.firstAccount ? "create" : "signin", S.firstAccount);
}
$("login-form").onsubmit = async (e) => {
  e.preventDefault(); $("login-error").textContent = "";
  const f = Object.fromEntries(new FormData(e.target));
  if (authMode === "create" && f.password !== f.password2) { $("login-error").textContent = "The two passwords do not match."; return; }
  try {
    const r = await api("POST", authMode === "create" ? "/api/register" : "/api/login", { username: f.username, password: f.password, display_name: f.display_name || "" });
    e.target.reset(); S.token = r.token; localStorage.setItem("est_token", r.token); await boot();
  } catch (err) { $("login-error").textContent = err.message; }
};
$("logout").onclick = signOut;
$("change-pw").onclick = () => modal(`<form><h3>Change your password</h3>
  <label>Current password<input name="current" type="password" autocomplete="current-password"></label>
  <label>New password (at least 8 characters)<input name="new" type="password" required minlength="8" autocomplete="new-password"></label>
  <label>Repeat new password<input name="again" type="password" required minlength="8" autocomplete="new-password"></label>
  <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Change password</button></div></form>`,
  async (f) => {
    if (f.new !== f.again) throw new Error("The two new passwords do not match.");
    const r = await api("PUT", "/api/me/password", { current: f.current, new: f.new });
    S.token = r.token; localStorage.setItem("est_token", r.token); toast("Password changed");
  });

async function refreshMe() {
  const me = await api("GET", "/api/me"); S.user = me.user; S.llm = me.llm; renderTop();
}
async function boot() {
  if (!S.token) return showLogin();
  try { await refreshMe(); } catch { return showLogin(); }
  $("login").classList.add("hidden"); $("app").classList.remove("hidden");
  await loadClients();
  if (S.user.role === "ADMIN") S.view = "admin";   // the administrator keeps the default data and does not estimate projects
  else if (!S.llm.configured) S.view = "provider";
  renderSidebar(); renderMain();
}

const ROLE_LABEL = { ARCHITECT: "Solutions Architect", ADMIN: "Administrator" };
const initials = () => (S.user.display_name || S.user.username).split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const STAGES = [["requirements", "Requirements", "📄"], ["questions", "Questions", "📌"], ["estimate", "Estimate", "📊"]];
function renderTop() {
  const l = S.llm || {};
  $("llm-pill").className = "pill " + (l.simulated ? "sim" : l.configured ? "ok" : "bad");
  $("llm-pill").textContent = l.simulated ? "Simulated AI · sample projects only" : l.configured ? `AI: ${l.provider} · ${l.model}` : "Choose an AI provider";
  $("user-chip").innerHTML = `<span class="avatar">${esc(initials())}</span>${esc(S.user.display_name || S.user.username)} <span class="role-tag">${esc(ROLE_LABEL[S.user.role])}</span>`;
  $("side-user").innerHTML = `<div class="side-user"><span class="avatar">${esc(initials())}</span><div><b>${esc(S.user.display_name || S.user.username)}</b><span>${esc(ROLE_LABEL[S.user.role])}</span><div class="org">Enterprise AI Delivery Hub</div></div></div>`;
}

// ------------------------------------------------------------------ sidebar
async function loadClients() { S.clients = await api("GET", "/api/clients"); }
async function loadProjects(cid) { S.projects[cid] = await api("GET", `/api/clients/${cid}/projects`); }

function renderSidebar() {
  const isAdmin = S.user.role === "ADMIN";
  const nav = (isAdmin ? ADMIN_PAGES : [["provider", "🤖 AI provider"]]).map(([k, l]) => `<a class="side-link ${S.view === k ? "active" : ""}" data-view="${k}">${l}</a>`);
  $("side-nav").innerHTML = nav.join("");
  $("side-nav").querySelectorAll("[data-view]").forEach((a) => (a.onclick = () => goView(a.dataset.view)));
  document.querySelector(".sidebar .side-head").style.display = isAdmin ? "none" : "";
  if (isAdmin) {
    $("client-list").innerHTML = `<p class="hint" style="padding:10px 14px">Administrator sign-in. You keep the default data every estimate uses: working time, public holidays, rate cards, users and the shared AI provider. Client projects are worked on by Solutions Architects.</p>`;
    return renderStages();
  }
  $("client-list").innerHTML = S.clients.length ? S.clients.map((c) => `
    <div class="client ${S.open[c.id] ? "open" : ""}">
      <div class="client-name" data-cid="${esc(c.id)}"><span>${esc(c.name)}</span>
        <span class="row" style="gap:6px;flex:none"><span class="muted small" data-del-client="${esc(c.id)}" data-cname="${esc(c.name)}" title="Delete client" style="cursor:pointer;opacity:0.7">🗑</span><span class="muted small">${S.open[c.id] ? "▾" : "▸"}</span></span></div>
      ${S.open[c.id] ? `<a class="proj ${S.view === "consolidated" && S.cid === c.id ? "active" : ""}" data-cons="${esc(c.id)}">📊 All use cases (Consolidated)</a>`
        + (S.projects[c.id] || []).map((p) => `<div class="row" style="padding-right:8px;gap:2px;flex-wrap:nowrap"><a class="proj ${p.id === S.pid ? "active" : ""}" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" data-cid="${esc(c.id)}" data-pid="${esc(p.id)}">${esc(p.name)}</a><a class="small muted" data-del-proj="${esc(p.id)}" data-cid="${esc(c.id)}" data-pname="${esc(p.name)}" title="Delete use case" style="padding:4px 4px;cursor:pointer;opacity:0.7">🗑</a></div>`).join("")
        + `<a class="proj proj-new" data-newproj="${esc(c.id)}">+ New use case / project</a><a class="proj proj-new" data-share="${esc(c.id)}" data-name="${esc(c.name)}">👥 Share with a colleague</a>` : ""}
    </div>`).join("") : `<p class="hint" style="padding:0 8px">No clients yet. Create one with +.</p>`;
  $("client-list").querySelectorAll(".client-name").forEach((el) => (el.onclick = async (ev) => {
    if (ev.target.closest("[data-del-client]")) return;
    const cid = el.dataset.cid; S.open[cid] = !S.open[cid];
    if (S.open[cid]) await loadProjects(cid); renderSidebar();
  }));
  $("client-list").querySelectorAll("[data-del-client]").forEach((el) => (el.onclick = (ev) => {
    ev.stopPropagation(); confirmDeleteClient(el.dataset.delClient, el.dataset.cname);
  }));
  $("client-list").querySelectorAll("[data-del-proj]").forEach((el) => (el.onclick = (ev) => {
    ev.stopPropagation(); confirmDeleteProject(el.dataset.cid, el.dataset.delProj, el.dataset.pname);
  }));
  $("client-list").querySelectorAll("[data-cons]").forEach((el) => (el.onclick = () => openConsolidated(el.dataset.cons)));
  $("client-list").querySelectorAll("[data-pid]").forEach((el) => (el.onclick = () => openProject(el.dataset.cid, el.dataset.pid)));
  $("client-list").querySelectorAll("[data-share]").forEach((el) => (el.onclick = async () => {
    let who = [];
    try { who = await api("GET", `/api/clients/${el.dataset.share}/members`); } catch (e) { return toast(e.message, true); }
    modal(`<form><h3>Share ${esc(el.dataset.name)}</h3>
      <p class="small">People with access: ${who.map((u) => esc(u.display_name || u.username)).join(", ") || "only you"}.</p>
      <label>Colleague's user name<input name="username" required minlength="2"></label>
      <p class="hint">They see and can work on every project of this client. They need an account first.</p>
      <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Give access</button></div></form>`,
      async (f) => { await api("POST", `/api/clients/${el.dataset.share}/members`, { username: f.username }); toast(`${f.username} now has access`); });
  }));
  $("client-list").querySelectorAll("[data-newproj]").forEach((el) => (el.onclick = () => newProject(el.dataset.newproj)));
  renderStages();
}
const ADMIN_PAGES = [["admin", "⚙️ Default settings"], ["users", "👥 Users"], ["evaluation", "📊 Evaluation"], ["provider", "🤖 Shared AI provider"]];
function goView(v) { S.view = v; S.pid = null; S.st = null; renderSidebar(); renderMain(); }
function renderStages() {
  const el = $("top-stages");
  if (S.user.role === "ADMIN") {   // the administrator's pages
    el.innerHTML = ADMIN_PAGES.map(([k, l]) => `<div class="tstage ${S.view === k ? "active" : ""}" data-view="${k}">${l}</div>`).join("");
    el.querySelectorAll("[data-view]").forEach((d) => (d.onclick = () => goView(d.dataset.view)));
    return;
  }
  if (S.view !== "project" || !S.st) {   // the architect's three steps stay in view; they open once a project is chosen
    el.innerHTML = STAGES.map(([k, l, i], n) => `<div class="tstage off" title="Open a project first"><span class="n">${n + 1}</span>${i} ${l}</div>`).join("");
    el.querySelectorAll(".tstage").forEach((d) => (d.onclick = () => toast("Open a project in the list on the left first, or create one with +.")));
    return;
  }
  const st = S.st, nOpen = st.client_questions.filter((q) => q.status === "open").length;
  const done = { requirements: st.requirements.length > 0, questions: st.requirements.length > 0 && !nOpen && !st.assumed_parameters.length,
    estimate: st.estimates.some((e) => e.status === "final") };
  const count = { questions: nOpen, estimate: st.estimates.length };
  el.innerHTML = STAGES.map(([k, l, i], n) =>
    `<div class="tstage ${S.tab === k ? "active" : ""} ${done[k] ? "done" : ""}" data-stage="${k}" title="Step ${n + 1} of ${STAGES.length}"><span class="n">${done[k] ? "✓" : n + 1}</span>${i} ${l}${count[k] ? `<span class="c">${count[k]}</span>` : ""}</div>`).join("");
  el.querySelectorAll("[data-stage]").forEach((d) => (d.onclick = () => goTab(d.dataset.stage)));
}
function goTab(t, sub) {
  S.tab = t; if (sub) S.sub = sub; renderMain();
  if (S.tab === "estimate" && !S.estimate) loadLatestEstimate();
  if (S.tab === "estimate" && S.sub === "activity") loadActivity();
}
$("new-client").onclick = () => modal(`<form><h3>New client</h3>
  <label>Client name<input name="name" required minlength="2"></label>
  <label>Industry (optional)<input name="industry"></label>
  <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Create</button></div></form>`,
  async (f) => { const c = await api("POST", "/api/clients", f); await loadClients(); S.open[c.id] = true; await loadProjects(c.id); renderSidebar(); newProject(c.id); });

function newProject(cid) {
  modal(`<form><h3>New project</h3><label>Project / engagement name<input name="name" required minlength="2"></label>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Create</button></div></form>`,
    async (f) => { const p = await api("POST", `/api/clients/${cid}/projects`, f); await loadProjects(cid); openProject(cid, p.id); });
}

function confirmDeleteClient(cid, name) {
  modal(`<form><h3>Delete client "${esc(name)}"?</h3>
    <p class="small">This permanently removes <b>${esc(name)}</b>, all of its use cases, uploaded files, requirements, and estimates.</p>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn danger" type="submit">Delete client</button></div></form>`,
    async () => {
      await api("DELETE", `/api/clients/${cid}`);
      delete S.projects[cid]; delete S.open[cid];
      if (S.cid === cid) { S.cid = null; S.pid = null; S.st = null; S.estimate = null; S.cons = null; S.view = "empty"; }
      await loadClients(); renderSidebar(); renderMain();
      toast(`Deleted client "${name}"`);
    });
}
function confirmDeleteProject(cid, pid, name) {
  modal(`<form><h3>Delete use case "${esc(name)}"?</h3>
    <p class="small">This permanently removes <b>${esc(name)}</b>, its uploaded files, requirements, and all estimate versions.</p>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn danger" type="submit">Delete use case</button></div></form>`,
    async () => {
      await api("DELETE", `/api/clients/${cid}/projects/${pid}`);
      await loadProjects(cid);
      if (S.pid === pid) { S.pid = null; S.st = null; S.estimate = null; S.view = "empty"; }
      else if (S.view === "consolidated" && S.cid === cid) { await openConsolidated(cid, S.consMode); return; }
      renderSidebar(); renderMain();
      toast(`Deleted use case "${name}"`);
    });
}
async function openProject(cid, pid, tab) {
  activity = [];
  S.cid = cid; S.pid = pid; S.view = "project"; S.estimate = null; S.sel = null; S.active = null;
  S.open[cid] = true; if (!S.projects[cid]) await loadProjects(cid);
  await loadProject();
  S.tab = tab || (S.st.estimates.length ? "estimate" : "requirements"); S.sub = "parameters";
  renderSidebar(); renderMain();
  if (S.tab === "estimate") loadLatestEstimate();
}
async function loadProject() { S.st = await api("GET", P()); }

// ------------------------------------------------------------------ main router
async function openConsolidated(cid, mode, selectedIds) {
  S.cid = cid; S.pid = null; S.view = "consolidated"; S.st = null; S.estimate = null; S.consMode = mode || "consolidated";
  S.open[cid] = true; if (!S.projects[cid]) await loadProjects(cid);
  const qs = Array.isArray(selectedIds) ? `?projects=${encodeURIComponent(selectedIds.join(","))}` : "";
  S.cons = await api("GET", `/api/clients/${cid}/consolidated${qs}`);
  S.consSel = new Set((S.cons.usecases || []).filter((u) => u.selected !== false).map((u) => u.project_id));
  renderSidebar(); renderMain();
}
function renderConsolidated(m) {
  const d = S.cons;
  if (!d) { m.innerHTML = `<div class="card">Loading client consolidated estimate...</div>`; return; }
  const mode = S.consMode || "consolidated";
  const sm = d.summary, eo = d.effort_only;
  const selSet = S.consSel || new Set(d.usecases.filter((u) => u.selected !== false).map((u) => u.project_id));
  const kpi = (lbl, val, sub) => `<div class="kpi"><div class="k-lbl">${lbl}</div><div class="k-val">${val}</div>${sub ? `<div class="k-sub">${sub}</div>` : ""}</div>`;
  const ucRows = d.usecases.map((u) => `<tr style="${selSet.has(u.project_id) ? "" : "opacity:0.5"}">
    <td><input type="checkbox" data-csel="${esc(u.project_id)}" style="width:auto" ${selSet.has(u.project_id) ? "checked" : ""}></td>
    <td><b>${esc(u.name)}</b>${u.custom_roles && u.custom_roles.length ? ` <span class="badge info" title="Custom roles">${esc(u.custom_roles.join(", "))}</span>` : ""}${u.excluded_phases && u.excluded_phases.length ? ` <span class="badge warn" title="Phase-focused estimate">${18 - u.excluded_phases.length}/18 phases</span>` : ""}</td>
    <td>${u.estimated ? `<span class="badge ${u.status === "final" ? "ok" : "warn"}">${esc(u.status)} v${u.version}</span>` : `<span class="badge">not estimated</span>`}</td>
    <td class="small">${u.estimated ? `${esc(u.tier || "")} · ${esc(u.domain || "")}` : "—"}</td>
    <td class="num">${u.estimated ? u.task_count : "—"}</td>
    <td class="num">${u.estimated ? fmt(u.summary.delivery) : "—"}</td>
    <td class="num">${u.estimated ? fmt(u.summary.pm_overhead) : "—"}</td>
    <td class="num">${u.estimated ? fmt(u.summary.contingency) : "—"}</td>
    <td class="num"><b>${u.estimated ? fmt(u.summary.total) : "—"}</b></td>
    <td class="small">${u.estimated ? `${esc(u.start_date)} → ${esc(u.end_date)}` : "—"}</td>
    ${eo ? "" : `<td class="num">${u.estimated && u.cost ? `${esc(u.cost.currency)} ${fmt(u.cost.total_cost, 0)}` : "—"}</td>`}
    <td><button class="btn sm" data-open-uc="${esc(u.project_id)}">${u.estimated ? "Open estimate →" : "Add requirements →"}</button></td>
  </tr>`).join("");
  m.innerHTML = `
    <div class="page-head">
      <div><span class="ph-icon">📊</span><div><div class="crumb">${esc(d.client_name)} · Client-level estimation</div><h2>${mode === "consolidated" ? "Consolidated Client Estimate (Selected Use Cases)" : "Use-Case-Wise Estimation"}</h2></div></div>
      <div class="row">
        <span class="badge ${d.validation_status === "BLOCKED" ? "bad" : d.validation_status === "PROVISIONAL" ? "warn" : "ok"}">${esc(d.validation_status || "PROVISIONAL")}</span>
        <span class="badge ${d.pending_usecases ? "warn" : "ok"}">${d.selected_usecases} selected · ${d.estimated_usecases} estimated</span>
        <button class="btn sm ${mode === "consolidated" ? "primary" : ""}" id="cmode-all">Consolidated</button>
        <button class="btn sm ${mode === "usecase" ? "primary" : ""}" id="cmode-uc">Use-case-wise</button>
        <button class="btn sm" id="cons-xlsx">⬇ Export Excel</button>
        <button class="btn sm danger" id="cons-del-client" title="Delete this client and all its use cases">🗑 Delete client</button>
      </div>
    </div>
    ${d.validation_issues && d.validation_issues.length ? `<div class="banner ${d.validation_status === "BLOCKED" ? "bad" : "warn"}"><b>Validation (${esc(d.validation_status)}):</b> ${d.validation_issues.length} issue(s) propagated/detected. Export Excel &rarr; <i>Validation</i> sheet for full details.</div>` : ""}
    ${d.pending_usecases ? `<div class="banner warn"><b>${d.pending_usecases} selected use case(s) not yet estimated.</b> Only estimated selected use cases are included in the consolidated totals below.</div>` : ""}
    ${d.cost.mixed_currencies ? `<div class="banner warn"><b>Mixed currencies detected</b> across selected use cases. Review each use case's cost individually before quoting.</div>` : ""}
    ${d.shared_dedup && d.shared_dedup.duplicated_shared_removed > 0 ? `<div class="banner info"><b>Shared-effort deduplication:</b> ${d.shared_dedup.shared_task_count} deliverable(s) reviewed. Gross: <b>${fmt(d.gross_summary ? d.gross_summary.total : d.shared_dedup.shared_effort_gross)} PD</b> &rarr; Deduplicated consolidated total: <b>${fmt(d.shared_dedup.deduplicated_total)} PD</b> (${fmt(d.shared_dedup.duplicated_shared_removed)} PD removed).</div>` : ""}
    <div class="kpis">
      ${kpi("Total effort (selected use cases)", `${fmt(sm.total)} PD`, `${fmt(d.effort_hours, 0)} hours · ${d.total_tasks} tasks`)}
      ${kpi("Combined timeline span", d.schedule.start_date ? `${d.schedule.start_date} → ${d.schedule.end_date}` : "—", `Sum of avg FTE: ${fmt(d.schedule.average_fte)}`)}
      ${eo ? "" : kpi(`Total cost (${esc(d.cost.currency)})`, fmt(d.cost.total_cost, 0), `Delivery ${fmt(d.cost.delivery_cost, 0)} · PM OH ${fmt(d.cost.pm_overhead_cost, 0)}`)}
      ${kpi("Use cases included", `${d.estimated_usecases} / ${d.total_usecases}`, `${d.selected_usecases} selected`)}
    </div>
    <div class="card"><div class="card-head"><div><h3>Select use cases for ${esc(d.client_name)}</h3><div class="hint">Tick the use cases to proceed with in the consolidated total, or open any use case individually.</div></div>
      <div class="row"><button class="btn sm" id="cons-all" type="button">Select all</button><button class="btn sm primary" id="cons-apply" type="button">Recalculate selected</button></div></div>
      <div class="table-wrap"><table class="small"><thead><tr><th></th><th>Use case</th><th>Status</th><th>Tier · Domain</th><th class="num">Tasks</th><th class="num">Delivery</th><th class="num">PM OH</th><th class="num">Cont.</th><th class="num">Total PD</th><th>Dates</th>${eo ? "" : `<th class="num">Cost</th>`}<th></th></tr></thead><tbody>
        ${ucRows || `<tr><td colspan="12" class="muted">No use cases yet for this client. Add one with "+ New use case / project" in the sidebar.</td></tr>`}
        ${d.estimated_usecases > 0 ? `<tr style="font-weight:700;border-top:2px solid var(--line)"><td></td><td>TOTAL (${d.estimated_usecases} selected)</td><td></td><td></td><td class="num">${d.total_tasks}</td><td class="num">${fmt(sm.delivery)}</td><td class="num">${fmt(sm.pm_overhead)}</td><td class="num">${fmt(sm.contingency)}</td><td class="num">${fmt(sm.total)}</td><td class="small">${esc(d.schedule.start_date || "")} → ${esc(d.schedule.end_date || "")}</td>${eo ? "" : `<td class="num">${esc(d.cost.currency)} ${fmt(d.cost.total_cost, 0)}</td>`}<td></td></tr>` : ""}
      </tbody></table></div></div>
    ${mode === "consolidated" && d.estimated_usecases ? `
      <div class="grid2">
        <div class="card"><div class="card-head"><h3>Consolidated role breakdown</h3><span class="hint">Across selected use cases</span></div>
          <table class="small"><thead><tr><th>Role</th><th class="num">Days</th><th class="num">Share</th>${eo ? "" : `<th class="num">Cost</th>`}<th>Use cases</th></tr></thead><tbody>
            ${d.roles.map((r) => `<tr><td><b>${esc(r.title)}</b> <span class="badge">${esc(r.role)}</span></td><td class="num">${fmt(r.days)}</td><td class="num">${d.summary.delivery + d.summary.pm_tasks ? fmt(r.days / (d.summary.delivery + d.summary.pm_tasks) * 100, 0) : 0}%</td>${eo ? "" : `<td class="num">${fmt(r.cost, 0)}</td>`}<td class="muted">${esc(r.usecases.join(", "))}</td></tr>`).join("")}
          </tbody></table></div>
        <div class="card"><div class="card-head"><h3>Consolidated phase breakdown</h3><span class="hint">Earliest start to latest end per phase</span></div>
          <table class="small"><thead><tr><th>Phase</th><th class="num">Effort (PD)</th><th>Span</th></tr></thead><tbody>
            ${d.phases.map((p) => `<tr><td><b>${esc(p.phase)}</b> ${esc(p.name)}</td><td class="num">${fmt(p.effort_days)}</td><td class="muted">${esc(p.start_date || "")} → ${esc(p.end_date || "")}</td></tr>`).join("")}
          </tbody></table></div>
      </div>` : ""}`;
  $("cmode-all").onclick = () => { S.consMode = "consolidated"; renderMain(); };
  $("cmode-uc").onclick = () => { S.consMode = "usecase"; renderMain(); };
  $("cons-all").onclick = () => { m.querySelectorAll("[data-csel]").forEach((c) => { c.checked = true; }); };
  $("cons-apply").onclick = () => {
    const ids = [...m.querySelectorAll("[data-csel]:checked")].map((c) => c.dataset.csel);
    if (!ids.length) { toast("Select at least one use case to consolidate.", true); return; }
    openConsolidated(d.client_id, mode, ids);
  };
  $("cons-xlsx").onclick = () => {
    const ids = [...m.querySelectorAll("[data-csel]:checked")].map((c) => c.dataset.csel);
    const qs = ids.length ? `?projects=${encodeURIComponent(ids.join(","))}` : "";
    download(`/api/clients/${d.client_id}/consolidated.xlsx${qs}`, `${d.client_name} consolidated estimate.xlsx`);
  };
  $("cons-del-client").onclick = () => confirmDeleteClient(d.client_id, d.client_name);
  m.querySelectorAll("[data-open-uc]").forEach((b) => (b.onclick = () => openProject(d.client_id, b.dataset.openUc, "estimate")));
}
function renderMain() {
  const m = $("main");
  if (S.view === "admin") return renderAdmin(m);
  if (S.view === "evaluation") return renderEvaluation(m);
  if (S.view === "users") return renderUsers(m);
  if (S.view === "provider") return renderProvider(m);
  if (S.view === "consolidated") return renderConsolidated(m);
  if (S.view !== "project" || !S.st) {
    const steps = [["📄", "Requirements", "Create a client and a project in the sidebar, then paste or upload what the client sent. Click Analyse and estimate."],
      ["📌", "Questions and assumptions", "The AI lists what the material does not say, and what it assumed meanwhile. Answer what you can; change or remove any assumption that is not valid."],
      ["📊", "Estimate", "A first estimate is ready straight away. It is recalculated whenever you answer or change something. The Excel workbook and the PDF report are saved in the project's output folder."]];
    m.innerHTML = `<div class="empty"><div><h2>Select or create a client project</h2>
      <p>From a client's requirements to an effort estimate, in three steps.</p>
      <div class="start-steps">${steps.map(([i, t, d], n) => `<div class="start-step"><div class="n">${n + 1}</div><div><b>${i} ${t}</b><div class="small muted">${d}</div></div></div>`).join("")}</div></div></div>`;
    return;
  }
  const st = S.st, rd = st.readiness;
  m.innerHTML = `
    <div class="page-head"><div><span class="ph-icon">🏗️</span><div><div class="crumb">${esc(st.client_name)} · Solutions Architect workspace</div><h2>${esc(st.project.name)}</h2></div></div>
      <div class="row">${busyHtml()} <button class="btn sm" id="goto-cons" title="Switch to consolidated estimate across all use cases of this client">📊 All use cases (Client total)</button> <button class="btn sm danger" id="del-this-proj" title="Delete this use case">🗑 Delete</button> ${readinessBadge(rd)}</div></div>
    ${!st.llm.configured ? `<div class="banner bad">No AI provider is configured, so requirement analysis and clarification are unavailable. <a data-goto-admin>Choose one on the AI provider page</a>.</div>` : ""}
    <div id="tab-body"></div>`;
  renderStages();
  const gc = $("goto-cons"); if (gc) gc.onclick = () => openConsolidated(S.cid, "consolidated");
  const dp = $("del-this-proj"); if (dp) dp.onclick = () => confirmDeleteProject(S.cid, S.pid, st.project.name);
  m.querySelectorAll("[data-goto-admin]").forEach((a) => (a.onclick = () => { S.view = "provider"; renderSidebar(); renderMain(); }));
  const body = $("tab-body");
  (({ requirements: tabRequirements, estimate: tabEstimate, questions: tabQuestions })[S.tab] || tabRequirements)(body);
}
const readOnly = () => false;

function readinessBadge(rd) {
  if (!rd) return `<span class="badge">Not analysed</span>`;
  if (rd.ready) return `<span class="badge ok">Everything resolved</span>`;
  return `<span class="badge warn">${rd.open_client_questions} open question(s) · understanding ${pct(rd.project_confidence)}</span>`;
}
const STATUS = {
  open: ["Being checked", "accent"], clarified: ["Clarified", "ok"], clarified_with_assumptions: ["Clear, with assumptions", "warn"],
  awaiting_client: ["Has open questions", "info"], needs_decision: ["Needs decision", "bad"], deferred: ["Deferred", ""],
};
const statusBadge = (s) => { const [l, c] = STATUS[s] || [s, ""]; return `<span class="badge ${c}">${esc(l)}</span>`; };
const confBar = (c, thr = 0.95) => `<div class="conf"><div class="bar ${c >= thr ? "ok" : c >= 0.6 ? "warn" : "bad"}"><span style="width:${Math.round(c * 100)}%"></span></div><b>${pct(c)}</b></div>`;

// ------------------------------------------------------------------ requirements tab
function tabRequirements(el) {
  const st = S.st, reqs = st.requirements;
  el.innerHTML = `
    <div class="grid2">
      <div class="card"><div class="card-head"><h3>Client requirements (paste)</h3>
        ${readOnly() ? "" : `<button class="btn sm" id="save-intake">Save text</button>`}</div>
        <textarea id="intake" rows="12" placeholder="Paste the client's brief, RFP extract, email or meeting notes..." ${readOnly() ? "disabled" : ""}>${esc(S.intakeDraft && S.intakeDraft.id === st.project.id ? S.intakeDraft.text : st.project.intake_text)}</textarea>
      </div>
      <div class="card"><div class="card-head"><h3>Documents</h3></div>
        ${readOnly() ? "" : `<div class="drop" id="drop">Drop files here or click to upload<br><span class="hint">PDF, Word, Excel (.xlsx/.xlsm incl. the estimator workbook), CSV, TXT, MD. Max 25 MB.</span>
          <input type="file" id="file" multiple class="hidden" accept=".pdf,.docx,.xlsx,.xlsm,.csv,.txt,.md,.json"></div>`}
        <table style="margin-top:10px"><tbody>${st.documents.map((d) => `<tr><td>${esc(d.filename)}</td>
          <td class="muted small">${fmt(d.chars, 0)} chars${d.workbook_fields ? ` · ${d.workbook_fields} delivery parameters read from '02 Inputs'` : ""}</td>
          <td>${readOnly() ? "" : `<button class="btn sm danger" data-deldoc="${esc(d.id)}">Remove</button>`}</td></tr>`).join("") || `<tr><td class="muted">No documents yet.</td></tr>`}</tbody></table>
      </div>
    </div>
    ${readOnly() ? "" : `<div class="card row"><div><b>Analyse and estimate</b><div class="hint">The AI reads the material, lists the requirements, notes what is unclear as open questions, and a first estimate is calculated from what is known so far.
      ${reqs.length ? "<br><b>Analysing again replaces the current requirements, questions and answers.</b>" : ""}</div></div>
      <span class="spacer"></span>${reqs.length && !st.readiness.first_pass_done ? `<button class="btn" id="resume-pass" ${S.busy ? "disabled" : ""}>Continue checking</button>` : ""}<button class="btn primary" id="analyze" ${S.busy || !st.llm.configured ? "disabled" : ""}>${reqs.length ? "Analyse again" : "Analyse and estimate"}</button></div>`}
    ${reqs.length ? `<div class="card"><div class="card-head"><h3>Requirements (${reqs.length - 1})</h3>
      ${readOnly() ? "" : `<button class="btn sm" id="add-req">+ Add requirement</button>`}</div>
      <div class="table-wrap"><table><thead><tr><th>Ref</th><th>Requirement</th><th>Category</th><th>Priority</th><th>Status</th><th style="width:150px">How well understood</th><th></th></tr></thead><tbody>
      ${reqs.map((r) => `<tr><td class="mono">${esc(r.ref)}</td><td><b>${esc(r.title)}</b><div class="small muted">${esc(r.description)}</div>
        ${r.source_quote ? `<div class="quote">${esc(r.source_quote)}</div>` : ""}
        ${r.rubric && r.rubric._understanding && r.rubric._understanding.text ? `<div class="small" style="margin-top:4px"><b>AI understanding:</b> ${esc(r.rubric._understanding.text)}</div>` : ""}
        ${r.source_verified === 0 ? `<div class="untraced"><span class="badge bad">Not found in the client material</span> The AI's source quote for this requirement could not be found in what the client sent. ${readOnly() ? "" : `<button class="btn sm" data-keepreq="${esc(r.id)}">Keep it</button> or delete it.`}</div>` : ""}</td>
        <td class="small">${esc(r.category)}</td>
        <td>${r.kind === "profile" || readOnly() ? esc(r.priority) : `<select data-prio="${esc(r.id)}">${["Must", "Should", "Could", "Won't"].map((p) => `<option ${p === r.priority ? "selected" : ""}>${p}</option>`).join("")}</select>`}</td>
        <td>${statusBadge(r.status)}</td><td>${confBar(r.confidence)}</td>
        <td>${r.kind === "profile" || readOnly() ? "" : `<button class="btn sm ghost" data-editreq="${esc(r.id)}">Edit</button><button class="btn sm ghost danger" data-delreq="${esc(r.id)}">Delete</button>`}</td></tr>`).join("")}
      </tbody></table></div></div>` : ""}`;
  if (readOnly()) return;
  $("intake").oninput = () => { S.intakeDraft = { id: S.st.project.id, text: $("intake").value }; };
  $("save-intake").onclick = () => { const text = $("intake").value; run("Saving...", async () => { await api("PUT", P() + "/intake", { text }); S.intakeDraft = null; await loadProject(); toast("Saved"); }); };
  const drop = $("drop"), file = $("file");
  drop.onclick = () => file.click();
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); };
  file.onchange = () => upload(file.files);
  el.querySelectorAll("[data-keepreq]").forEach((b) => (b.onclick = () => run("Saving...", async () => { await api("PATCH", `${P()}/requirements/${b.dataset.keepreq}`, { keep: true }); await loadProject(); toast("Requirement kept"); })));
  el.querySelectorAll("[data-deldoc]").forEach((b) => (b.onclick = () => run("Removing...", async () => { await api("DELETE", `${P()}/documents/${b.dataset.deldoc}`); await loadProject(); })));
  const an = $("analyze");
  if (an) an.onclick = () => {
    if (S.st.requirements.length && !confirm("Re-analysing replaces all requirements and clarification history. Continue?")) return;
    const text = $("intake") ? $("intake").value : S.st.project.intake_text;
    S.intakeDraft = { id: S.st.project.id, text };
    run("AI is reading the requirements. This can take up to a minute for long documents...", async () => {
      if (text !== S.st.project.intake_text) await api("PUT", P() + "/intake", { text });
      const r = await api("POST", P() + "/analyze");
      S.intakeDraft = null; await loadProject(); S.estimate = null;
      if ((r.result.warnings || []).length) toast(r.result.warnings[0], true);
      await recalc(); S.tab = "estimate"; S.sub = "parameters";
    });
  };
  const rp = $("resume-pass"); if (rp) rp.onclick = () => run("AI is checking the requirements...", async () => { await recalc(); S.tab = "estimate"; S.sub = "parameters"; });
  el.querySelectorAll("[data-prio]").forEach((s) => (s.onchange = () => run("Saving...", async () => { await api("PATCH", `${P()}/requirements/${s.dataset.prio}`, { priority: s.value }); await loadProject(); })));
  el.querySelectorAll("[data-delreq]").forEach((b) => (b.onclick = () => confirm("Delete this requirement and its clarification history?") &&
    run("Deleting...", async () => { await api("DELETE", `${P()}/requirements/${b.dataset.delreq}`); await loadProject(); })));
  el.querySelectorAll("[data-editreq]").forEach((b) => (b.onclick = () => reqForm(S.st.requirements.find((r) => r.id === b.dataset.editreq))));
  const add = $("add-req"); if (add) add.onclick = () => reqForm(null);
}
function reqForm(r) {
  const cats = ["Functional", "Data", "AI / Model", "Integration", "Reporting & UI", "Security & Compliance", "Non-functional", "Operations", "Deliverable"];
  modal(`<form><h3>${r ? "Edit " + esc(r.ref) : "Add requirement"}</h3>
    <label>Title<input name="title" required value="${esc(r?.title)}"></label>
    <label>Description<textarea name="description" rows="5" required>${esc(r?.description)}</textarea></label>
    <div class="grid2"><label>Category<select name="category">${cats.map((c) => `<option ${c === r?.category ? "selected" : ""}>${c}</option>`).join("")}</select></label>
    <label>Priority<select name="priority">${["Must", "Should", "Could", "Won't"].map((p) => `<option ${p === r?.priority ? "selected" : ""}>${p}</option>`).join("")}</select></label></div>
    <p class="hint">The AI checks the ${r ? "changed" : "new"} requirement and the estimate is recalculated.</p>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save</button></div></form>`,
    async (f) => { r ? await api("PATCH", `${P()}/requirements/${r.id}`, f) : await api("POST", P() + "/requirements", f); await loadProject(); renderMain(); setTimeout(() => run("Recalculating...", () => recalc()), 0); });
}
async function upload(files) {
  for (const f of files) {
    await run(`Reading ${f.name}...`, async () => {
      const fd = new FormData(); fd.append("file", f);
      const r = await api("POST", P() + "/documents", fd);
      toast(`${r.filename}: ${fmt(r.chars, 0)} characters${r.workbook_fields ? `, ${r.workbook_fields} parameters from the estimator workbook` : ""}`);
    });
  }
  await loadProject(); renderMain();
}

// ------------------------------------------------------------------ automatic checking and recalculation
const OWNER_SHORT = { client_business: "Client business", client_it: "Client IT", internal_team: "Internal team", architect: "Me, later" };
async function clarifyAll() {
  for (let i = 0; i < 120; i++) {
    const r = await api("POST", P() + "/clarify-auto");
    S.busy = `AI is checking the requirements: ${r.checked} of ${r.total} done...`; renderMain();
    if (r.done) return;
  }
}
function changeText(e) {
  const p = e.result.previous, tot = e.result.summary.total;
  if (!p) return `Version ${e.version}: ${fmt(tot)} person-days`;
  const d = tot - p.total;
  return `Version ${e.version}: ${fmt(tot)} person-days (${Math.abs(d) < 0.05 ? "no change from" : (d > 0 ? "+" : "−") + fmt(Math.abs(d)) + " against"} version ${p.version})`;
}
/* Re-check whatever changed, then calculate a new version from everything known so far. Call inside run(). */
async function recalc() {
  await loadProject();
  if (S.st.llm.configured && S.st.requirements.some((r) => ["open", "deferred"].includes(r.status))) {
    try { await clarifyAll(); } catch (e) { toast(`The AI check did not finish (${e.message}). The estimate uses what was checked so far.`, true); }
  }
  S.busy = "Calculating the estimate..."; renderMain();
  const e = await api("POST", P() + "/estimates?quick=1");
  await loadProject(); S.estimate = e;
  if (e.files && e.files.problem) toast(e.files.problem, true); else toast(changeText(e));
  promptSplitUseCases(e);
  return e;
}
function promptSplitUseCases(e) {
  const ucs = ((e && e.result && e.result.use_case_breakdown) || []).filter((u) => u.use_case && u.use_case !== "Shared Infrastructure & Governance");
  if (ucs.length < 2) return;
  const key = `${S.pid}:${ucs.map((u) => u.use_case).join("|")}`;
  S.splitPrompted = S.splitPrompted || {};
  if (S.splitPrompted[key]) return;
  S.splitPrompted[key] = true;
  modal(`<form><h3>${ucs.length} independent use cases detected</h3>
    <p class="small">This document contains <b>${ucs.length} separate use cases</b>:</p>
    <ul class="small" style="margin:6px 0 10px 18px">${ucs.map((u) => `<li><b>${esc(u.use_case)}</b> — ${(u.requirements || []).length} req(s), ${fmt(u.effort_days, 1)} direct PD</li>`).join("")}</ul>
    <p class="small">Would you like to treat each as a <b>separate use-case project</b>, generate individual estimates for each, and open one <b>deduplicated consolidated client estimate</b>?</p>
    <div class="row"><span class="spacer"></span>
      <button type="button" class="btn" data-close>Keep combined</button>
      <button type="submit" class="btn primary">Yes, split &amp; estimate each</button></div></form>`,
    async () => {
      await run("Creating separate use-case projects and estimating each...", async () => {
        const res = await api("POST", P() + "/split-use-cases");
        await loadProjects(S.cid);
        const ids = (res.created || []).map((x) => x.project_id);
        await openConsolidated(S.cid, "consolidated", ids);
        toast(`Created & estimated ${ids.length} separate use-case projects!`);
      });
    });
}

// ------------------------------------------------------------------ estimate tab
async function loadLatestEstimate(eid) {
  const list = S.st?.estimates || [];
  const id = eid || (list[0] && list[0].id);
  if (!id) { S.estimate = null; return renderMain(); }
  S.estimate = await api("GET", `${P()}/estimates/${id}`); renderMain();
}
function profileField(f, spec) {
  const cur = S.st.profile[f] || {}, opts = S.st.profile_options[f] || spec.options;
  const val = cur.value ?? "";
  const src = cur.source ? `<span class="src ${esc(cur.source)}" title="${esc(cur.evidence || "")}">${esc(cur.source === "ai" ? "unconfirmed" : cur.source === "derived" ? "typical" : cur.source)}</span>` : "";
  const confirmBtn = cur.source && ["ai", "derived"].includes(cur.source) ? ` <a data-confirm="${f}">confirm</a>` : "";
  let input;
  const dis = readOnly() ? "disabled" : "";
  if (opts) input = `<select data-pf="${f}" ${dis}><option value="">-</option>${opts.map((o) => `<option ${String(o) === String(val) ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  else input = `<input data-pf="${f}" type="${spec.type === "number" ? "number" : spec.type === "date" ? "date" : "text"}" ${spec.type === "number" ? 'min="0" step="any"' : ""} value="${esc(val)}" ${dis}>`;
  return `<label><span class="lh">${esc(spec.label)}${spec.required ? " *" : ""}${src}${confirmBtn}</span>${input}</label>`;
}
const SUBS = [["parameters", "Parameters & tasks"], ["summary", "Summary"], ["plan", "Plan & team"], ["ai", "AI workstream"], ["non_ai", "Non-AI workstream"], ["solution", "Solution & design"], ["sizing", "Sizing & materials"], ["files", "Versions & files"], ["activity", "Activity"]];
function tabEstimate(el) {
  const st = S.st, rd = st.readiness, e = S.estimate;
  if (!st.estimates.length) {
    el.innerHTML = `<div class="card row"><div><b>No estimate yet</b><div class="hint">${st.requirements.length ? "Calculate one from what is known so far." : "Add the client's requirements first (step 1)."}</div></div>
      <span class="spacer"></span>${busyHtml()}${st.requirements.length ? `<button class="btn primary" id="recalc" ${S.busy ? "disabled" : ""}>Calculate estimate</button>` : `<button class="btn primary" id="go-req">Go to Requirements</button>`}</div>`;
    const b = $("recalc"); if (b) b.onclick = () => run("Calculating...", () => recalc());
    const g = $("go-req"); if (g) g.onclick = () => goTab("requirements");
    return;
  }
  if (!e) { el.innerHTML = `<div class="card">Loading the estimate...</div>`; return; }
  const newest = st.estimates[0], isNewest = e.id === newest.id, nOpen = rd ? rd.open_client_questions : 0;
  const nAsm = st.assumptions.filter((a) => a.status !== "rejected").length + st.assumed_parameters.length;
  const final = e.status === "final";
  el.innerHTML = `
    <div class="card row"><div><b>Version ${e.version}</b> ${final ? `<span class="badge ok">final</span>` : `<span class="badge">draft</span>`}${isNewest ? "" : ` <span class="badge warn">not the newest version</span>`}
        <div class="hint">${rd && rd.ready ? "Every question and value is resolved." : `It rests on <a data-go-q>${nOpen} open question(s) and ${nAsm} assumption(s)</a>. It is recalculated when you answer or change them.`}</div></div>
      <span class="spacer"></span>${busyHtml()}
      <button class="btn" id="recalc" ${S.busy ? "disabled" : ""}>Recalculate</button>
      <button class="btn" data-xlsx="${esc(e.id)}" data-v="${e.version}">⬇ Excel</button><button class="btn" data-pdf="${esc(e.id)}" data-v="${e.version}">⬇ PDF report</button><button class="btn" data-pptx="${esc(e.id)}" data-v="${e.version}" title="Estimate slides for the solution pack">⬇ PowerPoint</button>
      ${isNewest && !final ? `<button class="btn primary" id="mark-final" ${S.busy ? "disabled" : ""} title="Declare this version the final estimate">Mark as final</button>` : ""}</div>
    <div class="tabs sub">${SUBS.map(([k, l]) => `<div class="tab ${S.sub === k ? "active" : ""}" data-sub="${k}">${l}</div>`).join("")}</div>
    <div id="sub-body"></div>`;
  el.querySelectorAll("[data-sub]").forEach((d) => (d.onclick = () => goTab("estimate", d.dataset.sub)));
  el.querySelectorAll("[data-go-q]").forEach((a) => (a.onclick = () => goTab("questions")));
  $("recalc").onclick = () => run("Calculating...", () => recalc());
  const mf = $("mark-final"); if (mf) mf.onclick = () => run("Saving...", async () => {
    try { await api("POST", `${P()}/estimates/${e.id}/final`); }
    catch (err) { if (confirm(err.message + "\n\nOpen Questions & assumptions now?")) { S.tab = "questions"; } return; }
    await loadProject(); await loadLatestEstimate(e.id); toast(`Version ${e.version} is the final estimate. Its Excel and PDF are in the output folder.`);
  });
  const body = $("sub-body");
  ({ summary: subSummary, plan: tabPlan, ai: tabAI, non_ai: tabNonAI, solution: subSolution, sizing: subSizing, parameters: subParameters, files: subFiles, activity: tabActivity })[S.sub](body);
  wireVersions(el);
}
function subSummary(el) {
  const e = S.estimate, r = e.result, p = r.previous;
  const row = (label, now, was, d = 1) => { const diff = Number(now) - Number(was), same = Math.abs(diff) < 0.05;
    return `<tr><td>${label}</td><td class="num">${fmt(was, d)}</td><td class="num"><b>${fmt(now, d)}</b></td><td class="num" style="color:${same ? "inherit" : diff > 0 ? "#ef4444" : "#10b981"}">${same ? "no change" : (diff > 0 ? "+" : "−") + fmt(Math.abs(diff), d)}</td></tr>`; };
  el.innerHTML = `${p ? `<div class="card"><div class="card-head"><h3>What changed since version ${p.version}</h3></div>
      <table><thead><tr><th></th><th class="num">Version ${p.version}</th><th class="num">Version ${e.version}</th><th class="num">Change</th></tr></thead><tbody>
      ${row("Total effort (person-days)", r.summary.total, p.total)}${S.st.effort_only ? "" : row("Range, low", r.range.low, p.low) + row("Range, high", r.range.high, p.high)}
      ${row("Duration (weeks)", r.schedule.resolved_weeks, p.weeks)}${S.st.effort_only ? "" : row(`Labour cost (${esc(r.cost.currency)})`, r.cost.total_cost, p.cost, 0)}
      <tr><td>End date</td><td class="num">${esc(p.end_date)}</td><td class="num"><b>${esc(r.schedule.end_date)}</b></td><td></td></tr></tbody></table></div>` : ""}
    ${r.scope ? `<div class="banner info"><b>Kind of solution:</b> ${esc(r.scope.solution_type)}. ${r.scope.fitted
        ? `The task list is fitted to it: ${r.scope.left_out} standard task(s) left out as not needed, ${r.scope.added} added for this kind of solution.`
        : "The full standard task list is used (fitting is switched off)."} <a data-go-sub="parameters">Change</a></div>` : ""}
    ${(r.excluded_roles || []).length ? `<div class="banner warn"><b>Excluded role(s):</b> ${esc(r.excluded_roles.map((c) => ((S.st.roles || []).find((x) => x.code === c) || {}).title || c).join(", "))}. Tasks led by these roles are left out of this estimate. <a data-go-sub="parameters">Change</a></div>` : ""}
    ${(r.excluded_phases || []).length ? `<div class="banner warn"><b>Phase-focused estimate (${18 - r.excluded_phases.length} of 18 phases included).</b> Excluded phase(s): ${esc(r.excluded_phases.join(", "))}. <a data-go-sub="parameters">Change</a></div>` : ""}
    ${r.classification ? `<div class="banner info"><b>Classification:</b> ${esc(r.classification.primary_domain)}${r.classification.solution_subtype ? ` · ${esc(r.classification.solution_subtype)}` : ""} · AI app required: <b>${r.classification.ai_application_required ? "Yes" : "No"}</b> <span class="hint">(${Math.round((r.classification.confidence || 0) * 100)}% confidence — ${esc(r.classification.reasoning || "")})</span></div>` : ""}
    ${(r.use_case_breakdown || []).length >= 2 ? (() => {
      const ucs = r.use_case_breakdown;
      const directSum = ucs.reduce((a, u) => a + (Number(u.effort_days) || 0), 0) || 1;
      const mult = (r.summary.total || directSum) / directSum;
      return `<div class="card"><div class="card-head"><div><h3>Separate &amp; consolidated use-case estimations (${ucs.filter((u) => u.use_case !== "Shared Infrastructure & Governance").length} use cases detected)</h3>
        <div class="hint">Review each use case's share below, or split into <b>separate independent projects</b> (each with its own estimate, schedule, roles, Excel/PDF/PPTX, and deduplicated client rollup).</div></div>
        <div class="row"><span class="badge ok">Consolidated: ${fmt(r.summary.total)} PD</span>
          <button class="btn sm primary" id="split-ucs" type="button" ${S.busy ? "disabled" : ""}>⚡ Split into separate projects &amp; estimate each</button></div></div>
        <table class="small"><thead><tr><th>Use case / Shared</th><th>Requirements</th><th class="num">Tasks</th><th class="num">Direct PD</th><th class="num">Share</th><th class="num">Loaded PD (incl. PM &amp; cont.)</th></tr></thead><tbody>
        ${ucs.map((u) => { const d = Number(u.effort_days) || 0; return `<tr><td><b>${esc(u.use_case)}</b></td><td class="mono muted">${esc((u.requirements || []).join(", ") || "—")}</td><td class="num">${(u.task_ids || []).length}</td><td class="num">${fmt(d, 1)}</td><td class="num">${Math.round(d / directSum * 100)}%</td><td class="num"><b>${fmt(d * mult, 1)}</b></td></tr>`; }).join("")}
        <tr style="font-weight:700;border-top:2px solid var(--line)"><td>CONSOLIDATED TOTAL</td><td></td><td class="num">${ucs.reduce((a, u) => a + (u.task_ids || []).length, 0)}</td><td class="num">${fmt(directSum, 1)}</td><td class="num">100%</td><td class="num">${fmt(r.summary.total, 1)}</td></tr>
        </tbody></table></div>`;
    })() : ""}
    ${r.security_audit && (r.security_audit.security_controls || []).length ? `<div class="banner info"><b>Security controls detected:</b> ${esc(r.security_audit.security_controls.join(", "))} · Recommended posture: <b>${esc(r.security_audit.recommended_security_posture)}</b>${r.security_audit.security_review_required ? " · Security review required" : ""}</div>` : ""}
    ${r.validation ? `<div class="card"><div class="card-head"><div><h3>Pre-export validation &amp; maturity</h3><div class="hint">${r.validation.can_approve ? "No critical blockers remain." : "Critical issue(s) block final approval until resolved."}</div></div>
      <div class="row"><span class="badge ${r.validation.estimate_status === "Reviewed" ? "ok" : "warn"}">${esc(r.validation.estimate_status)}</span>
      <span class="badge ${r.validation.validation_status === "Pass" ? "ok" : r.validation.validation_status === "Blocked" ? "bad" : "warn"}">${esc(r.validation.validation_status)} (${r.validation.critical_issues} critical · ${r.validation.high_issues} high)</span></div></div>
      ${(r.validation.issues || []).length ? `<table class="small"><thead><tr><th>ID</th><th>Severity</th><th>Category</th><th>Issue</th><th>Recommendation</th></tr></thead><tbody>
        ${r.validation.issues.map((i) => `<tr><td class="mono">${esc(i.issue_id)}</td><td><span class="badge ${i.severity === "CRITICAL" ? "bad" : i.severity === "HIGH" ? "warn" : ""}">${esc(i.severity)}</span></td><td>${esc(i.category)}</td><td>${esc(i.description)}</td><td class="muted">${esc(i.recommendation)}</td></tr>`).join("")}
      </tbody></table>` : `<div class="small muted">All validation checks passed.</div>`}</div>` : ""}
    ${estimateView(e)}`;
  el.querySelectorAll("[data-go-sub]").forEach((a) => (a.onclick = () => goTab("estimate", a.dataset.goSub)));
  const sp = $("split-ucs");
  if (sp) sp.onclick = () => run("Creating separate use-case projects and estimating each...", async () => {
    const res = await api("POST", P() + "/split-use-cases");
    await loadProjects(S.cid);
    const ids = (res.created || []).map((x) => x.project_id);
    await openConsolidated(S.cid, "consolidated", ids);
    toast(`Created & estimated ${ids.length} separate use-case projects!`);
  });
}
function scopeCard() {
  const sc = S.st.scope;
  if (!sc) return `<div class="card row"><div><b>Kind of solution</b><div class="hint">Not worked out yet for this project. It decides which tasks apply.</div></div><span class="spacer"></span><button class="btn" id="scope-detect" ${S.busy ? "disabled" : ""}>Work it out</button></div>`;
  return `<div class="card"><div class="card-head"><div><h3>Kind of solution: ${esc(sc.solution_type)}</h3><div class="hint">Tick what this solution needs. Standard tasks for anything unticked are left out; extra tasks are added for the last four when ticked.</div></div>
      <div class="row"><button class="btn sm" id="scope-all" type="button">Select all</button><button class="btn sm" id="scope-clear" type="button">Clear</button><button class="btn sm" id="scope-detect" ${S.busy ? "disabled" : ""}>Work it out again</button></div></div>
    <div class="grid-form">${sc.capabilities.map((c) => `<label class="row" style="flex-direction:row;gap:8px;align-items:flex-start" title="${esc(c.quote || "")}">
      <input type="checkbox" data-cap="${esc(c.key)}" style="width:auto;margin-top:3px" ${c.needed ? "checked" : ""}><span>${esc(c.label)}${c.by === "architect" ? ` <span class="badge">set by you</span>` : ""}${c.quote ? `<div class="hint">“${esc(c.quote)}”</div>` : ""}</span></label>`).join("")}</div>
    <div class="row" style="margin-top:12px"><label class="row small" style="flex-direction:row;gap:6px"><input type="checkbox" id="scope-on" style="width:auto" ${sc.enabled ? "checked" : ""}> Fit the task list to this kind of solution</label>
      <span class="spacer"></span><button class="btn primary" id="scope-save" ${S.busy ? "disabled" : ""}>Save and recalculate</button></div></div>`;
}
function wireScope(el) {
  const sa = $("scope-all"); if (sa) sa.onclick = () => el.querySelectorAll("[data-cap]").forEach((c) => { c.checked = true; });
  const sc = $("scope-clear"); if (sc) sc.onclick = () => el.querySelectorAll("[data-cap]").forEach((c) => { c.checked = false; });
  const d = $("scope-detect"); if (d) d.onclick = () => run("AI is working out the kind of solution...", async () => { await api("POST", P() + "/scope/detect"); await recalc(); });
  const sv = $("scope-save"); if (sv) sv.onclick = () => {
    const capabilities = Object.fromEntries([...el.querySelectorAll("[data-cap]")].map((c) => [c.dataset.cap, c.checked])), enabled = $("scope-on").checked;
    run("Saving...", async () => { await api("PUT", P() + "/scope", { enabled, capabilities }); await recalc(); });
  };
}
function rolesCard() {
  const roles = S.st.roles || [];
  if (!roles.length) return "";
  const excluded = new Set(S.st.excluded_roles || []);
  const nInc = roles.length - excluded.size;
  const phases = S.st.phases || [];
  const drivers = S.st.scale_drivers || ["NONE"];
  const metaTag = (r) => {
    if (!r.custom) return "";
    const parts = [];
    if (r.phase) parts.push(r.phase);
    if (r.base_days) parts.push(`${fmt(r.base_days)}d base`);
    if (r.scale_driver && r.scale_driver !== "NONE") parts.push(r.scale_driver);
    if (r.uplift && r.uplift !== "NONE") parts.push(r.uplift);
    return parts.length ? `<div class="hint" style="color:var(--info)">${esc(parts.join(" · "))}</div>` : `<div class="hint" style="color:var(--warn)">No baseline effort set (add a task below)</div>`;
  };
  return `<div class="card"><div class="card-head"><div><h3>Roles included in this estimate</h3>
      <div class="hint">Uncheck roles this project does not need (for example AI / ML Engineer, MLOps Engineer or UX / UI Designer), or use <b>Other</b> to add any custom role with its estimation parameters.</div></div>
      <div class="row"><span class="badge ${excluded.size ? "warn" : "ok"}">${nInc} of ${roles.length} selected</span>
        <button class="btn sm" id="roles-all" type="button">Select all</button>
        <button class="btn sm" id="roles-clear" type="button">Clear</button></div></div>
    <div class="grid-form">${roles.map((r) => `<label class="row" style="flex-direction:row;gap:8px;align-items:flex-start" title="${esc(r.responsibilities || "")}">
      <input type="checkbox" data-role="${esc(r.code)}" style="width:auto;margin-top:3px" ${excluded.has(r.code) ? "" : "checked"}>
      <span style="flex:1"><b>${esc(r.title)}</b> <span class="badge">${esc(r.code)}</span>${r.custom ? ` <span class="badge info">custom</span> <a data-del-role="${esc(r.code)}" title="Remove custom role" style="color:var(--bad);margin-left:2px">&times;</a>` : ""}${metaTag(r)}${r.responsibilities ? `<div class="hint">${esc(r.responsibilities)}</div>` : ""}</span></label>`).join("")}</div>
    <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line2)">
      <div class="small" style="font-weight:700;margin-bottom:8px">Other — add a custom role (formula-driven effort, FTE &amp; cost)</div>
      <div class="grid-form">
        <label>Role name *<input id="custom-role-title" maxlength="80" placeholder="e.g. Salesforce Developer, DevOps Engineer"></label>
        <label>Short code (optional)<input id="custom-role-code" maxlength="12" placeholder="e.g. SFD"></label>
        <label>Primary phase *<select id="custom-role-phase">${phases.map((p) => `<option value="${esc(p.code)}" ${p.code === "P10" ? "selected" : ""}>${esc(p.code)} ${esc(p.name)}</option>`).join("")}</select></label>
        <label>Base days (Prod Grade, medium) *<input id="custom-role-days" type="number" min="0.25" max="200" step="0.5" value="10" title="Scaled automatically by tier, scale driver, uplift, and complexity"></label>
        <label>Scale driver<select id="custom-role-driver">${drivers.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("")}</select></label>
        <label>Uplift multiplier<select id="custom-role-uplift"><option value="NONE">None (1.0x)</option><option value="SEC">Security (SEC)</option><option value="COMP">Compliance (COMP)</option></select></label>
        <label>Day rate (optional)<input id="custom-role-rate" type="number" min="0" step="10" placeholder="Avg rate if blank"></label>
        <label>Responsibilities (optional)<input id="custom-role-resp" maxlength="300" placeholder="e.g. Apex, Flows, LWC, CRM integration"></label>
      </div>
      <div class="row" style="margin-top:10px">
        <span class="hint">Base days are scaled by the exact same Excel formula: tier &times; scale driver &times; uplift &times; complexity, then spread across the selected phase for weekly FTE.</span>
        <span class="spacer"></span>
        <button class="btn primary" id="custom-role-add" type="button" ${S.busy ? "disabled" : ""}>+ Add role &amp; recalculate</button>
      </div>
    </div>
    <div class="row" style="margin-top:12px"><span class="hint">Excluding Project / Delivery Manager also removes project management overhead. Custom roles are passed to the AI when tailoring tasks.</span>
      <span class="spacer"></span><button class="btn" id="roles-save" ${S.busy ? "disabled" : ""}>Use selected roles and recalculate</button></div></div>`;
}
function wireRoles(el) {
  const all = $("roles-all");
  if (all) all.onclick = () => el.querySelectorAll("[data-role]").forEach((c) => { c.checked = true; });
  const clr = $("roles-clear");
  if (clr) clr.onclick = () => el.querySelectorAll("[data-role]").forEach((c) => { c.checked = false; });
  const add = $("custom-role-add");
  if (add) add.onclick = () => {
    const title = ($("custom-role-title").value || "").trim();
    const code = ($("custom-role-code").value || "").trim();
    const phase = $("custom-role-phase").value || "P10";
    const base_days = Number($("custom-role-days").value);
    const scale_driver = $("custom-role-driver").value || "NONE";
    const uplift = $("custom-role-uplift").value || "NONE";
    const rateRaw = ($("custom-role-rate").value || "").trim();
    const day_rate = rateRaw === "" ? null : Number(rateRaw);
    const responsibilities = ($("custom-role-resp").value || "").trim();
    if (title.length < 2) { toast("Enter a role name (at least 2 characters).", true); return; }
    if (!(base_days > 0)) { toast("Enter base days greater than 0.", true); return; }
    if (day_rate !== null && (!(day_rate >= 0) || Number.isNaN(day_rate))) { toast("Day rate must be 0 or greater.", true); return; }
    run("Adding custom role and recalculating...", async () => {
      const r = await api("POST", P() + "/roles/custom", { title, code, phase, base_days, scale_driver, uplift, day_rate, responsibilities });
      S.st.roles = r.roles; S.st.excluded_roles = r.excluded;
      await recalc();
      toast(`Added ${r.role.title} (${r.role.code}) — scaled across ${r.role.phase}`);
    });
  };
  el.querySelectorAll("[data-del-role]").forEach((a) => (a.onclick = (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    const code = a.dataset.delRole;
    run(`Removing custom role ${code} and recalculating...`, async () => {
      const r = await api("DELETE", `${P()}/roles/custom/${encodeURIComponent(code)}`);
      S.st.roles = r.roles; S.st.excluded_roles = r.excluded;
      await recalc();
      toast(`Removed custom role ${code}`);
    });
  }));
  const sv = $("roles-save");
  if (sv) sv.onclick = () => {
    const included = [...el.querySelectorAll("[data-role]:checked")].map((c) => c.dataset.role);
    if (!included.length) { toast("Select at least one role to include in the estimate.", true); return; }
    run("Saving roles and recalculating...", async () => { await api("PUT", P() + "/roles", { included }); await recalc(); });
  };
}
const PHASE_PRESETS = {
  all: null,
  dev: ["P06", "P07", "P08", "P09", "P10"],
  test: ["P11", "P15"],
  deploy: ["P13", "P14", "P16"],
  design: ["P01", "P02", "P03", "P04", "P05"],
};
function phasesCard() {
  const phases = S.st.phases || [];
  if (!phases.length) return "";
  const excluded = new Set(S.st.excluded_phases || []);
  const nInc = phases.length - excluded.size;
  return `<div class="card"><div class="card-head"><div><h3>Phases included in this estimate</h3>
      <div class="hint">Focus on specific project phases (for example only <b>Development</b> now, and <b>Testing &amp; Evaluation</b> later). Tasks outside the checked phases are left out of effort, schedule and cost.</div></div>
      <div class="row"><span class="badge ${excluded.size ? "warn" : "ok"}">${nInc} of ${phases.length} selected</span>
        <button class="btn sm" id="phases-all" type="button">Select all</button>
        <button class="btn sm" id="phases-clear" type="button">Clear</button></div></div>
    <div class="row" style="margin-bottom:10px">
      <span class="hint">Quick presets:</span>
      <button class="btn sm" type="button" data-ph-preset="all">All</button>
      <button class="btn sm" type="button" data-ph-preset="design">Discovery &amp; Design</button>
      <button class="btn sm" type="button" data-ph-preset="dev">Development only</button>
      <button class="btn sm" type="button" data-ph-preset="test">Testing &amp; Evaluation</button>
      <button class="btn sm" type="button" data-ph-preset="deploy">Deploy &amp; Ops</button>
    </div>
    <div class="grid-form">${phases.map((p) => `<label class="row" style="flex-direction:row;gap:8px;align-items:flex-start">
      <input type="checkbox" data-phase="${esc(p.code)}" style="width:auto;margin-top:3px" ${excluded.has(p.code) ? "" : "checked"}>
      <span><b>${esc(p.code)}</b> ${esc(p.name)}</span></label>`).join("")}</div>
    <div class="row" style="margin-top:12px"><span class="hint">Excluding P18 (Project Management &amp; Governance) also removes PM overhead.</span>
      <span class="spacer"></span><button class="btn primary" id="phases-save" ${S.busy ? "disabled" : ""}>Use selected phases and recalculate</button></div></div>`;
}
function wirePhases(el) {
  const pa = $("phases-all"); if (pa) pa.onclick = () => el.querySelectorAll("[data-phase]").forEach((c) => { c.checked = true; });
  const pc = $("phases-clear"); if (pc) pc.onclick = () => el.querySelectorAll("[data-phase]").forEach((c) => { c.checked = false; });
  el.querySelectorAll("[data-ph-preset]").forEach((b) => (b.onclick = () => {
    const keep = PHASE_PRESETS[b.dataset.phPreset];
    el.querySelectorAll("[data-phase]").forEach((c) => { c.checked = !keep || keep.includes(c.dataset.phase); });
  }));
  const sv = $("phases-save");
  if (sv) sv.onclick = () => {
    const included = [...el.querySelectorAll("[data-phase]:checked")].map((c) => c.dataset.phase);
    if (!included.length) { toast("Select at least one phase to include in the estimate.", true); return; }
    run("Saving phases and recalculating...", async () => { await api("PUT", P() + "/phases", { included }); await recalc(); });
  };
}
function subParameters(el) {
  const st = S.st, sd = st.suggested_drivers, t = st.tailoring || {};
  const fields = Object.entries(st.profile_fields);
  const sug = sd ? [["usecases", (sd.usecases || []).length, (sd.usecases || []).join(", ")], ["integrations", sd.integrations.length, sd.integrations.join(", ")],
    ["datasources", sd.datasources.length, sd.datasources.join(", ")], ["personas", sd.personas.length, sd.personas.join(", ")], ["channels", sd.channels.length, sd.channels.join(", ")]]
    .filter(([, n]) => n > 0) : [];
  el.innerHTML = `
    ${scopeCard()}
    <div class="card"><div class="card-head"><h3>Delivery parameters</h3><span class="hint">Green = read from the client's material · blue = set by you · amber = assumption · red = counted or typical value, not yet confirmed</span></div>
      <div class="grid-form">${fields.map(([f, spec]) => profileField(f, spec)).join("")}</div>
      ${sug.length ? `<div class="banner info" style="margin-top:14px"><b>Counts found in the requirements</b><table class="small"><tbody>${sug.map(([f, n, names]) =>
        `<tr><td>${esc(st.profile_fields[f].label)}</td><td class="num"><b>${n}</b></td><td>${esc(names)}</td><td><a data-usesug="${f}" data-n="${n}">use</a></td></tr>`).join("")}</tbody></table></div>` : ""}
      <div class="row" style="margin-top:12px"><span class="hint">Change a value, then recalculate.</span><span class="spacer"></span><button class="btn primary" id="recalc2" ${S.busy ? "disabled" : ""}>Recalculate</button></div>
    </div>
    ${rolesCard()}
    ${phasesCard()}
    <div class="card"><div class="card-head"><div><h3>Tasks specific to this solution (optional)</h3><div class="hint">The AI can propose extra tasks, and standard tasks to drop, for this particular solution — or add a task manually below (for example to assign work to a custom role). Only the ones you tick are used.</div></div>
      <button class="btn" id="tailor" ${S.busy || !st.llm.configured ? "disabled" : ""}>${t.add ? "Propose again" : "Propose changes"}</button></div>
      ${(t.add || []).length || (t.remove || []).length ? `<table class="small"><thead><tr><th></th><th>Change</th><th>Phase</th><th>Role</th><th class="num">Proposed days</th><th>Why</th></tr></thead><tbody>
        ${(t.add || []).map((x) => `<tr><td><input type="checkbox" data-tadd="${esc(x.task_id)}" ${x.accepted ? "checked" : ""}></td><td><span class="badge ok">add</span> ${esc(x.task)}</td><td>${esc(x.phase)}</td><td>${esc(x.primary_role)}</td><td class="num">${fmt(x.base_days)}</td><td>${esc(x.rationale)} <span class="muted">${esc((x.requirement_refs || []).join(", "))}</span></td></tr>`).join("")}
        ${(t.remove || []).map((x) => `<tr><td><input type="checkbox" data-trem="${esc(x.task_id)}" ${x.accepted ? "checked" : ""}></td><td><span class="badge bad">drop</span> ${esc(x.task_id)}</td><td></td><td></td><td></td><td>${esc(x.reason)}</td></tr>`).join("")}
      </tbody></table><div class="row" style="margin-top:8px"><button class="btn sm" id="tailor-all" type="button">Select all</button><button class="btn sm" id="tailor-clear" type="button">Clear</button><button class="btn sm primary" id="save-tailor">Use the ticked changes and recalculate</button></div>` : t.add ? `<div class="muted small">No changes proposed. The standard task list covers this scope.</div>` : ""}
      <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line2)">
        <div class="small" style="font-weight:700;margin-bottom:8px">Add a task manually (including for custom roles)</div>
        <div class="row" style="align-items:flex-end">
          <label style="flex:1;min-width:160px">Phase<select id="mt-phase">${(st.phases || []).map((p) => `<option value="${esc(p.code)}">${esc(p.code)} ${esc(p.name)}</option>`).join("")}</select></label>
          <label style="flex:2;min-width:200px">Task name<input id="mt-task" maxlength="200" placeholder="e.g. CI/CD pipeline & deployment"></label>
          <label style="flex:1;min-width:160px">Role<select id="mt-role">${(st.roles || []).filter((r) => !(st.excluded_roles || []).includes(r.code)).map((r) => `<option value="${esc(r.code)}">${esc(r.title)} (${esc(r.code)})</option>`).join("")}</select></label>
          <label style="width:100px">Base days<input id="mt-days" type="number" min="0.25" max="200" step="0.5" value="5"></label>
          <button class="btn" id="mt-add" type="button" ${S.busy ? "disabled" : ""}>+ Add & recalculate</button>
        </div>
      </div>
    </div>`;
  el.querySelectorAll("[data-pf]").forEach((i) => (i.onchange = () => setProfile({ [i.dataset.pf]: i.value })));
  el.querySelectorAll("[data-confirm]").forEach((a) => (a.onclick = () => setProfile({ [a.dataset.confirm]: S.st.profile[a.dataset.confirm].value })));
  el.querySelectorAll("[data-usesug]").forEach((a) => (a.onclick = () => setProfile({ [a.dataset.usesug]: Number(a.dataset.n) })));
  $("recalc2").onclick = () => run("Calculating...", () => recalc());
  wireScope(el);
  wireRoles(el);
  wirePhases(el);
  const tb = $("tailor"); if (tb) tb.onclick = () => run("AI is looking for tasks specific to this solution...", async () => { await api("POST", P() + "/tailoring"); await loadProject(); });
  const ta = $("tailor-all"); if (ta) ta.onclick = () => el.querySelectorAll("[data-tadd],[data-trem]").forEach((c) => { c.checked = true; });
  const tc = $("tailor-clear"); if (tc) tc.onclick = () => el.querySelectorAll("[data-tadd],[data-trem]").forEach((c) => { c.checked = false; });
  const sv = $("save-tailor"); if (sv) sv.onclick = () => {
    const add = [...el.querySelectorAll("[data-tadd]:checked")].map((c) => c.dataset.tadd), remove = [...el.querySelectorAll("[data-trem]:checked")].map((c) => c.dataset.trem);
    run("Calculating...", async () => { await api("PUT", P() + "/tailoring/accept", { add, remove }); await recalc(); });
  };
  const mta = $("mt-add"); if (mta) mta.onclick = () => {
    const task = ($("mt-task").value || "").trim(), phase = $("mt-phase").value, primary_role = $("mt-role").value, base_days = Number($("mt-days").value);
    if (task.length < 2) { toast("Enter a task name.", true); return; }
    if (!(base_days > 0)) { toast("Enter base days greater than 0.", true); return; }
    run("Adding task and recalculating...", async () => { await api("POST", P() + "/tailoring/add", { phase, task, primary_role, base_days }); await recalc(); });
  };
}
function subFiles(el) {
  el.innerHTML = `${versions()}<div class="card"><h3>Where the files are</h3><p class="small">Every version is saved as <span class="mono">Estimate_v&lt;number&gt;.xlsx</span>, <span class="mono">Estimate_v&lt;number&gt;.pdf</span> and <span class="mono">Estimate_v&lt;number&gt;.pptx</span> in this project's output folder on the computer that runs the estimator:</p>
    <p class="mono small" style="word-break:break-all">${esc(S.st.output_folder)}</p><p class="hint">The documents you uploaded are next to it, in the input folder.</p></div>`;
}
async function setProfile(body) {
  try { const r = await api("PATCH", P() + "/profile", body); S.st.profile = r.profile; S.st.readiness = r.readiness; await loadProject(); renderMain(); }
  catch (e) { toast(e.message, true); renderMain(); }
}
function versions() {
  const list = S.st.estimates; if (!list.length) return "";
  return `<div class="card"><div class="card-head"><h3>Estimate versions</h3><span class="hint">Click a version to look at it</span></div><table><thead><tr><th>Version</th><th>Created</th><th class="num">Total person-days</th><th>Status</th><th></th></tr></thead><tbody>
    ${list.map((e) => `<tr class="click ${S.estimate && S.estimate.id === e.id ? "active" : ""}" data-est="${esc(e.id)}"><td>v${e.version}</td><td class="small">${esc(e.created_at.replace("T", " ").slice(0, 16))}</td>
      <td class="num">${fmt(e.total)}</td><td>${e.status === "final" ? '<span class="badge ok">final</span>' : e.status === "superseded" ? '<span class="badge warn">earlier final</span>' : '<span class="badge">draft</span>'}</td>
      <td class="row" style="justify-content:flex-end">
        <button class="btn sm" data-xlsx="${esc(e.id)}" data-v="${e.version}">Excel</button><button class="btn sm" data-pdf="${esc(e.id)}" data-v="${e.version}">PDF</button><button class="btn sm" data-pptx="${esc(e.id)}" data-v="${e.version}" title="Estimate slides for the solution pack">PowerPoint</button>${S.user.role === "ADMIN" ? `<button class="btn sm" data-xlsxd="${esc(e.id)}" data-v="${e.version}" title="Adds the calculation columns. Administrators only.">Calculation detail</button>` : ""}</td></tr>`).join("")}
  </tbody></table></div>`;
}
function wireVersions(el) {
  el.querySelectorAll("[data-est]").forEach((r) => (r.onclick = (e) => { if (e.target.tagName !== "BUTTON") loadLatestEstimate(r.dataset.est); }));
  el.querySelectorAll("[data-xlsx]").forEach((b) => (b.onclick = () => download(`${P()}/estimates/${b.dataset.xlsx}/export.xlsx`, `${S.st.project.name} v${b.dataset.v}.xlsx`)));
  el.querySelectorAll("[data-pdf]").forEach((b) => (b.onclick = () => {
    const dt = (S.dayGenerated && S.dayGenerated[b.dataset.pdf]) || (S.dayTasks && S.dayTasks.id === b.dataset.pdf) ? 1 : 0;
    download(`${P()}/estimates/${b.dataset.pdf}/report.pdf?day_tasks=${dt}`, `${S.st.project.name} v${b.dataset.v}.pdf`);
  }));
  el.querySelectorAll("[data-pptx]").forEach((b) => (b.onclick = () => download(`${P()}/estimates/${b.dataset.pptx}/slides.pptx`, `${S.st.project.name} v${b.dataset.v}.pptx`)));
  el.querySelectorAll("[data-xlsxd]").forEach((b) => (b.onclick = () => download(`${P()}/estimates/${b.dataset.xlsxd}/export.xlsx?detail=1`, `${S.st.project.name} v${b.dataset.v} calculation detail.xlsx`)));
}
function roundHalf(v) { return v && v > 0 ? Math.ceil(v * 2 - 1e-9) / 2 : 0; }
function roundedHeadcountByWeek(sch) {
  return (sch.weeks || []).map((_, wi) => (sch.role_loading || []).reduce((sum, r) => sum + roundHalf(r.weekly_fte[wi]), 0));
}
function estimateView(e) {
  const r = e.result, s = r.summary, sch = r.schedule, c = r.cost, rg = r.range, eo = S.st.effort_only;
  const phases = [...new Set(r.tasks.map((t) => t.phase))];
  const heads = roundedHeadcountByWeek(sch);
  const peakHead = Math.max(0, ...heads);
  const avgHead = heads.length ? roundHalf(heads.reduce((a, b) => a + b, 0) / heads.length) : roundHalf(sch.average_fte);
  return `
    <h3 style="margin:6px 0 12px">Version ${e.version} <span class="muted small">· engine ${esc(r.engine_version)} · model ${esc(r.model_version)}</span></h3>
    ${r.warnings.filter((w) => !(S.st.effort_only && w.includes("rate card"))).map((w) => `<div class="banner warn">${esc(w)}</div>`).join("")}
    <div class="kpis">
      <div class="kpi"><div class="label">Total effort</div><div class="value">${fmt(s.total)} PD</div><div class="sub">${eo ? "" : `Range ${fmt(rg.low)} to ${fmt(rg.high)} PD`}${r.effort_hours ? `${eo ? "" : " · "}${fmt(r.effort_hours, 0)} hours at ${fmt(r.hours_per_day, 0)} h/day` : ""}</div></div>
      <div class="kpi"><div class="label">Duration</div><div class="value">${fmt(sch.resolved_weeks)} wks</div><div class="sub">${sch.stretched ? `stretched from ${fmt(sch.reference_weeks)} wks` : `reference ${fmt(sch.reference_weeks)} wks`} · ${esc(sch.start_date)} to ${esc(sch.end_date)}</div></div>
      <div class="kpi"><div class="label">Team</div><div class="value">${avgHead} FTE</div><div class="sub">average · peak headcount ${peakHead}</div></div>
      ${eo ? `<div class="kpi"><div class="label">Tasks</div><div class="value">${r.task_count}</div><div class="sub">in ${phases.length} phases · ${c.roles.length} roles</div></div>` : `<div class="kpi"><div class="label">Total labour cost (${esc(c.currency)})</div><div class="value green">${fmt(c.total_cost, 0)}</div><div class="sub">${esc(!c.rate_card_region || c.rate_card_region === "Default" ? "default rate card" : c.rate_card_region + " rate card")}${c.is_placeholder ? " · placeholder" : ""}</div></div>`}
    </div>
    <div class="grid2">
      <div class="card"><h3>Effort breakdown</h3><table><tbody>
        <tr><td>Delivery effort (P01 to P17)</td><td class="num">${fmt(s.delivery)}</td></tr><tr><td>PM & governance tasks (P18)</td><td class="num">${fmt(s.pm_tasks)}</td></tr>
        <tr><td>PM overhead</td><td class="num">${fmt(s.pm_overhead)}</td></tr><tr><td>Contingency</td><td class="num">${fmt(s.contingency)}</td></tr>
        <tr><td><b>Total person-days</b></td><td class="num"><b>${fmt(s.total)}</b></td></tr></tbody></table></div>
      <div class="card"><h3>Effort by role</h3>${eo ? `<table><thead><tr><th>Role</th><th class="num">Days</th></tr></thead><tbody>
        ${c.roles.map((x) => `<tr><td>${esc(x.title)}</td><td class="num">${fmt(x.days, 2)}</td></tr>`).join("")}
        <tr><td>PM overhead</td><td class="num">${fmt(s.pm_overhead, 2)}</td></tr><tr><td>Contingency</td><td class="num">${fmt(s.contingency, 2)}</td></tr>
      </tbody></table>` : `<table><thead><tr><th>Role</th><th class="num">Days</th><th class="num">Day rate</th><th class="num">Cost</th></tr></thead><tbody>
        ${c.roles.map((x) => `<tr><td>${esc(x.title)}</td><td class="num">${fmt(x.days, 2)}</td><td class="num">${fmt(x.day_rate, 0)}</td><td class="num">${fmt(x.cost, 0)}</td></tr>`).join("")}
        <tr><td>PM overhead</td><td></td><td></td><td class="num">${fmt(c.pm_overhead_cost, 0)}</td></tr><tr><td>Contingency</td><td></td><td></td><td class="num">${fmt(c.contingency_cost, 0)}</td></tr>
      </tbody></table>`}</div>
    </div>
    <div class="card"><div class="card-head"><h3>Task breakdown (${r.task_count} tasks)</h3>
      <select id="phase-filter" style="width:auto"><option value="">All phases</option>${phases.map((p) => `<option>${esc(p)}</option>`).join("")}</select></div>
      <div class="table-wrap"><table class="small"><thead><tr><th>ID</th><th>Phase</th><th>Task</th><th>Role</th><th class="num">Effort (PD)</th><th>Source</th></tr></thead>
      <tbody id="task-rows">${taskRows(r.tasks, "")}</tbody></table></div></div>`;
}
function taskRows(tasks, ph) {
  return tasks.filter((t) => !ph || t.phase === ph).map((t) => `<tr class="${t.excluded ? "excluded" : ""}" title="${esc(t.exclusion_reason || t.rationale || "")}">
    <td class="mono">${esc(t.task_id)}</td><td>${esc(t.phase)}</td><td>${esc(t.task)}</td><td>${esc(t.primary_role)}</td>
    <td class="num"><b>${fmt(t.effort_days, 2)}</b></td><td class="small">${esc(t.source)}</td></tr>`).join("");
}
document.addEventListener("change", (e) => {
  if (e.target.id === "phase-filter" && S.estimate) $("task-rows").innerHTML = taskRows(S.estimate.result.tasks, e.target.value);
});

// ------------------------------------------------------------------ plan tab
function tabPlan(el) {
  if (!S.estimate) { el.innerHTML = `<div class="card">No estimate yet.</div>`; return; }
  const sch = S.estimate.result.schedule, total = sch.resolved_working_days;
  const ticks = []; const stepW = Math.max(1, Math.ceil(sch.weeks.length / 12)); const perWeek = sch.working_days_per_week || 5;
  sch.weeks.forEach((_, i) => { if (i % stepW === 0) ticks.push(`<span style="left:${(i * perWeek / total) * 100}%">Week ${i + 1}</span>`); });
  const fmtHalf = (v) => { const r = roundHalf(v); return r ? String(r) : ""; };
  const headByWeek = roundedHeadcountByWeek(sch);
  const heat = (v) => { const rv = roundHalf(v); const top = Math.max(1, ...sch.role_loading.map((r) => roundHalf(r.peak_fte))); const a = Math.min(1, rv / top); return `background: rgba(47,91,211,${(0.08 + a * 0.6).toFixed(2)}); color:${a > 0.6 ? "#fff" : "inherit"}`; };
  el.innerHTML = `
    <div class="card"><div class="card-head"><h3>Phase plan</h3><span class="hint">${sch.weeks.length} weeks · ${total} working days · phase overlap and calendar applied</span></div>
      <div class="gantt"><div class="g-scale"><span></span><div class="g-ticks">${ticks.join("")}</div></div>
      ${sch.phases.map((p) => `<div class="g-row"><span>${esc(p.phase)} ${esc(p.name)} <span class="muted">(${fmt(p.effort_days)} PD)</span></span>
        <div class="g-track"><div class="g-bar ${p.phase === "P18" ? "pm" : ""}" title="Week ${Math.floor(p.start_day / perWeek) + 1} to Week ${Math.max(1, Math.ceil(p.end_day / perWeek))}" style="left:${(p.start_day / total) * 100}%;width:${Math.max(0.6, ((p.end_day - p.start_day) / total) * 100)}%"></div></div></div>`).join("")}</div>
      ${sch.holidays_in_window.length ? `<p class="hint">Holidays skipped: ${sch.holidays_in_window.map((h) => esc(h.name)).join(" · ")}</p>` : ""}
      ${sch.partial_calendar_week_note ? `<p class="hint"><b>Calendar reconciliation:</b> ${esc(sch.partial_calendar_week_note)}</p>` : ""}
      ${sch.weekend ? `<p class="hint">${esc(S.estimate.result.profile.geography)} calendar · no work on ${esc(sch.weekend.join(", ") || "no weekly rest day")} · leave and buffer ${fmt(sch.leave_and_buffer * 100)}% of working time${sch.leave_and_buffer_from === "project" ? "" : " (default)"}${sch.cover_days ? ` · ${fmt(sch.cover_days)} person-days of cover in the team size` : ""}</p>` : ""}
    </div>
    <div class="card"><div class="card-head"><h3>Resource loading (FTE per week)</h3>${sch.stretched ? `<span class="badge warn">Stretched: ${esc(sch.binding_constraints.join("; "))}</span>` : `<span class="badge ok">Feasible within caps</span>`}</div>
      <div class="table-wrap"><table class="heat"><thead><tr><th>Role</th><th class="num">Peak</th>${sch.weeks.map((_, i) => `<th class="num" style="white-space:nowrap">Week ${i + 1}</th>`).join("")}</tr></thead><tbody>
      ${sch.role_loading.map((r) => `<tr><td>${esc(r.title)}${r.flag === "NO TASKS" ? ` <span class="badge warn" title="No tasks are assigned to this role yet. Add a task or run Propose changes under Parameters & tasks.">no tasks yet</span>` : ""}</td><td class="num"><b>${fmtHalf(r.peak_fte)}</b></td>${r.weekly_fte.map((v) => `<td class="num" style="${heat(v)}">${fmtHalf(v)}</td>`).join("")}</tr>`).join("")}
      <tr><td><b>Team headcount</b> <span class="hint">(rounded up per role)</span></td><td></td>${headByWeek.map((v) => `<td class="num"><b>${v ? String(v) : "0"}</b></td>`).join("")}</tr>
      </tbody></table></div></div>
    <div class="card"><h3>Roles and responsibilities</h3><table><thead><tr><th>Role</th><th class="num">Days</th><th>Responsibilities</th></tr></thead><tbody>
      ${S.estimate.result.roles.map((r) => `<tr><td>${esc(r.title)}</td><td class="num">${fmt(r.days)}</td><td class="small">${esc(r.responsibilities)}</td></tr>`).join("")}</tbody></table></div>
    <div class="card" id="day-card"></div>`;
  dayCard();
}
function dayCard() {
  const el = $("day-card"); if (!el || !S.estimate) return;
  const d = S.dayTasks && S.dayTasks.id === S.estimate.id ? S.dayTasks : null;
  if (!d) {
    el.innerHTML = `<div class="row"><div><b>Day-by-day tasks</b><div class="hint">Who works on which task on each working day. The Excel file has the same list on the "Day-wise tasks" sheet.</div></div>
      <span class="spacer"></span><button class="btn" id="day-load">Show day by day</button></div>`;
    $("day-load").onclick = async () => {
      el.innerHTML = `<span class="busy"><span class="spin"></span>Loading...</span>`;
      try { const r = await api("GET", `${P()}/estimates/${S.estimate.id}/day-tasks`); S.dayTasks = { id: S.estimate.id, rows: r.rows, cal: r.calendar, week: 1 }; S.dayGenerated = S.dayGenerated || {}; S.dayGenerated[S.estimate.id] = true; }
      catch (e) { toast(e.message, true); }
      dayCard();
    };
    return;
  }
  const weeks = [...new Set(d.rows.map((r) => r.week))], rows = d.rows.filter((r) => r.week === d.week), cal = d.cal;
  const inWeek = cal ? cal.holidays.filter((h) => rows.length && h.date >= rows[0].date && h.date <= rows[rows.length - 1].date) : [];
  const perDay = {}; rows.forEach((r) => { perDay[r.day] = (perDay[r.day] || 0) + (r.people ?? r.effort); });
  const dayNums = [...new Set(rows.map((r) => r.day))];
  el.innerHTML = `<div class="card-head"><div><h3>Day-by-day tasks</h3><span class="hint">${d.rows.length} rows in all${cal ? ` · ${esc(cal.region)} calendar, ${weeks.length} weeks` : ""}</span></div>
      <select id="day-week" style="width:auto">${weeks.map((w) => `<option value="${w}" ${w === d.week ? "selected" : ""}>Week ${w}</option>`).join("")}</select></div>
    ${cal ? `<p class="hint">No work is planned on ${esc(cal.weekend.join(", ") || "no weekly rest day")} or on the region's public holidays (${cal.holidays.length} skipped in this plan${inWeek.length ? `; this week: ${inWeek.map((h) => esc(h.name)).join(", ")}` : ""}).
      Leave and buffer: ${fmt(cal.leave_and_buffer_percent)}% of working time${cal.leave_and_buffer_from === "project" ? "" : " (default; set it in the delivery parameters)"}.
      "Planned" includes the contingency reserve and management overhead; "People needed" allows for leave and buffer.</p>
      ${cal.years_without_holidays.length ? `<div class="banner warn">Only fixed-date holidays are loaded for ${esc(cal.years_without_holidays.join(", "))} in ${esc(cal.region)}. The administrator adds that year's other holidays under Default settings.</div>` : ""}` : ""}
    <div class="table-wrap"><table class="small"><thead><tr><th>Week</th><th class="num">Day</th><th>Role</th><th>Task</th><th>Phase</th><th class="num">Effort that day (PD)</th><th class="num">Planned (PD)</th><th class="num">People needed</th><th class="num">Role total so far</th><th></th></tr></thead><tbody>
    ${rows.map((r, i) => `${i === 0 || rows[i - 1].day !== r.day ? `<tr><td colspan="10" style="background:var(--bg,#f6f7fb)"><b>Week ${r.week} · Day ${dayNums.indexOf(r.day) + 1}</b> <span class="muted">· ${fmt(perDay[r.day], 2)} people needed that day</span></td></tr>` : ""}
      <tr><td style="white-space:nowrap">Week ${r.week}</td><td class="num">${r.day}</td><td>${esc(r.role_title)}</td><td><span class="mono">${esc(r.task_id)}</span> ${esc(r.task)}</td><td>${esc(r.phase)}</td>
      <td class="num">${fmt(r.effort, 3)}</td><td class="num">${fmt(r.planned ?? r.effort, 3)}</td><td class="num">${fmt(r.people ?? r.effort, 3)}</td><td class="num">${fmt(r.cumulative, 2)}</td><td class="small muted">${esc(r.note)}</td></tr>`).join("")}</tbody></table></div>`;
  $("day-week").onchange = (e) => { d.week = Number(e.target.value); dayCard(); };
}

// ------------------------------------------------------------------ solution, design, sizing, bill of materials
const qty = (v) => (v === null || v === undefined || v === "") ? "" : (Math.abs(v) >= 1000 || Number.isInteger(Number(v)) ? fmt(v, 0) : fmt(v, 2));
const COMPONENT_FIELDS = [["purpose", "Purpose in this solution"], ["technology", "Technology / service choice"], ["decisions", "Key design decisions"], ["interfaces", "Interfaces in / out"],
  ["data", "Data handled and classification"], ["scalability", "Scalability and performance approach"], ["security", "Security and Responsible AI controls"],
  ["failure_modes", "Failure modes and mitigation"], ["dependencies", "Dependencies"], ["open_items", "Open items"]];
function writeSolution() {
  run("AI is writing the solution, the technical design and the bill of materials. This takes about a minute...", async () => {
    const r = await api("POST", P() + "/solution/generate"); await loadProject();
    toast(r.files && r.files.saved.length ? "Written. The Excel and PDF of the newest version now include it." : "Written.");
  });
}
function subSolution(el) {
  const x = S.st.extras || {}, sol = x.solution;
  const blockers = S.st.client_questions.filter((q) => q.status === "open" && q.priority === "Blocker").length;
  const can = !readOnly() && S.st.llm.configured && !blockers;
  const gate = blockers ? `<div class="banner warn"><b>${blockers} Blocker question(s) are still open.</b> Answer them, or accept their assumptions, before the solution is written. <a data-go-q2>Open Questions</a></div>` : "";
  const wireGate = () => el.querySelectorAll("[data-go-q2]").forEach((a) => (a.onclick = () => goTab("questions")));
  if (!sol) {
    el.innerHTML = `${gate}<div class="card row"><div><b>No solution outline yet</b><div class="hint">The AI writes the solution outline, the technical design of each component and the bill of materials from the clarified requirements, answers and assumptions.${S.st.llm.configured ? "" : " Choose an AI provider first."}</div></div>
      <span class="spacer"></span>${busyHtml()}<button class="btn primary" id="sol-write" ${S.busy || !can ? "disabled" : ""}>Write solution and design</button></div>`;
    const b = $("sol-write"); if (b) b.onclick = writeSolution;
    wireGate();
    return;
  }
  const open = S.compOpen || (S.compOpen = {});
  const conf = (c) => c ? `<span class="badge ${c === "High" ? "ok" : c === "Low" ? "bad" : "warn"}">${esc(c)}</span>` : "";
  el.innerHTML = `${gate}
    <div class="card row"><div><b>${sol.source === "workbook" ? "Taken from the uploaded workbook" : "Written by the AI from the requirements"}</b>
        <div class="hint">${sol.source === "workbook" ? "These are the workbook's own solution and design sheets, unchanged." : `Written ${esc((sol.generated_at || "").replace("T", " ").slice(0, 16))}. Review it before sending; write it again after the requirements or answers change.`}</div></div>
      <span class="spacer"></span>${busyHtml()}${readOnly() ? "" : `<button class="btn" id="sol-write" ${S.busy || !can ? "disabled" : ""}>${sol.source === "workbook" ? "Write a new one with the AI" : "Write again"}</button>`}</div>
    <div class="card"><div class="card-head"><h3>Solution outline</h3></div>
      <table><thead><tr><th style="width:22%">Section</th><th>Content</th><th style="width:110px">Refers to</th><th style="width:80px">Confidence</th></tr></thead><tbody>
      ${sol.sections.map((s) => `<tr><td><b>${esc(s.section)}</b></td><td>${esc(s.content)}</td><td class="small mono">${esc(s.references)}</td><td>${conf(s.confidence)}</td></tr>`).join("")}</tbody></table></div>
    <div class="card"><div class="card-head"><h3>Technical design (${sol.components.length} components)</h3><span class="hint">Click a component for its design</span></div>
      ${sol.components.map((c) => `<div style="border-top:1px solid var(--line, #e2e8f0);padding:10px 0"><div data-comp="${esc(c.id)}" style="cursor:pointer"><b>${open[c.id] ? "▾" : "▸"} <span class="mono">${esc(c.id)}</span> ${esc(c.component)}</b>
          <div class="small muted">${esc(c.purpose)}</div></div>
        ${open[c.id] ? `<table class="small" style="margin-top:8px"><tbody>${COMPONENT_FIELDS.slice(1).filter(([k]) => c[k]).map(([k, l]) => `<tr><td style="width:24%"><b>${l}</b></td><td>${esc(c[k])}</td></tr>`).join("")}</tbody></table>` : ""}</div>`).join("")}</div>`;
  const b = $("sol-write"); if (b) b.onclick = () => { if (confirm("Write the solution, the design and the bill of materials again with the AI? The current ones are replaced.")) writeSolution(); };
  el.querySelectorAll("[data-comp]").forEach((h) => (h.onclick = () => { open[h.dataset.comp] = !open[h.dataset.comp]; subSolution(el); }));
  wireGate();
}
const SIZE_SRC = { architect: ["set by you", ""], workbook: ["from the workbook", "ok"], parameters: ["from the parameters", "ok"], typical: ["typical value", "warn"] };
function subSizing(el) {
  const x = S.st.extras || {}, sz = x.sizing || { inputs: [], metrics: [] }, bom = x.bom || [];
  const cats = [...new Set(sz.metrics.map((m) => m.category))], typical = sz.inputs.filter((i) => i.source === "typical").length;
  el.innerHTML = `
    <div class="card"><div class="card-head"><div><h3>Sizing inputs</h3><span class="hint">How much the solution will be used. ${typical ? `${typical} of ${sz.inputs.length} are typical values nobody has confirmed.` : "All are set."} Sizing does not change the effort estimate.</span></div>${busyHtml()}</div>
      <div class="grid-form">${sz.inputs.map((i) => `<label>${esc(i.label)} <span class="badge ${SIZE_SRC[i.source][1]}">${SIZE_SRC[i.source][0]}</span>
        <input type="number" min="0" step="any" data-sz="${esc(i.field)}" value="${esc(i.value)}" ${readOnly() ? "disabled" : ""}></label>`).join("")}</div>
      <div class="row" style="margin-top:12px"><span class="hint">High availability: ${esc(sz.ha_dr || "")} (change it under Parameters &amp; tasks).</span><span class="spacer"></span>
        ${readOnly() ? "" : `<button class="btn primary" id="sz-save" ${S.busy ? "disabled" : ""}>Save and resize</button>`}</div></div>
    <div class="card"><div class="card-head"><h3>Sizing for the first year</h3></div>
      <div class="grid2" style="align-items:start">${[cats.slice(0, Math.ceil(cats.length / 2)), cats.slice(Math.ceil(cats.length / 2))].map((half) => `<table class="small"><tbody>
        ${half.map((c) => `<tr><td colspan="3"><b>${esc(c)}</b></td></tr>` + sz.metrics.filter((m) => m.category === c).map((m) => `<tr><td>${esc(m.metric)}</td><td class="num"><b>${qty(m.value)}</b></td><td class="small muted">${esc(m.unit)}</td></tr>`).join("")).join("")}
      </tbody></table>`).join("")}</div></div>
    <div class="card"><div class="card-head"><div><h3>Bill of materials (${bom.length})</h3><span class="hint">What has to be procured or provisioned. Quantities come from the sizing above. No prices; check every offering with the provider.</span></div></div>
      ${bom.length ? `<div class="table-wrap"><table class="small"><thead><tr><th>ID</th><th>Category</th><th>Component</th><th>Offering (to be verified)</th><th class="num">Quantity</th><th>Unit</th><th>Environment</th><th>Commercial model</th></tr></thead><tbody>
        ${bom.map((b) => `<tr title="${esc(b.note || "")}"><td class="mono">${esc(b.id)}</td><td>${esc(b.category)}</td><td><b>${esc(b.component)}</b><div class="muted">${esc(b.purpose)}</div></td><td>${esc(b.sku)}</td>
          <td class="num"><b>${qty(b.quantity)}</b></td><td>${esc(b.unit)}</td><td>${esc(b.environment)}</td><td>${esc(b.licence)}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted">Not written yet. It is written together with the solution: open <a data-go-sub="solution">Solution &amp; design</a>.</p>`}</div>`;
  el.querySelectorAll("[data-go-sub]").forEach((a) => (a.onclick = () => goTab("estimate", a.dataset.goSub)));
  const sp = $("split-ucs");
  if (sp) sp.onclick = () => run("Creating separate use-case projects and estimating each...", async () => {
    const res = await api("POST", P() + "/split-use-cases");
    await loadProjects(S.cid);
    const ids = (res.created || []).map((x) => x.project_id);
    await openConsolidated(S.cid, "consolidated", ids);
    toast(`Created & estimated ${ids.length} separate use-case projects!`);
  });
  const sv = $("sz-save"); if (sv) sv.onclick = () => {
    const body = {}; el.querySelectorAll("[data-sz]").forEach((i) => { const cur = sz.inputs.find((v) => v.field === i.dataset.sz); if (Number(i.value) !== Number(cur.value)) body[i.dataset.sz] = i.value; });
    if (!Object.keys(body).length) return toast("Change a value first.", true);
    run("Resizing...", async () => { await api("PUT", P() + "/sizing", body); await loadProject(); toast("Sizing updated."); });
  };
}

// ------------------------------------------------------------------ AI workstream tab
function tabAI(el) {
  if (!S.estimate) { el.innerHTML = `<div class="card">No estimate yet.</div>`; return; }
  const r = S.estimate.result, ai = r.ai_workstream, total = r.schedule.resolved_working_days;
  if (!ai || !ai.domains.length) { el.innerHTML = `<div class="card">This estimate has no AI work${r.profile.domain === "Generic Software" ? ": the solution domain is Generic Software. Change it under Parameters & tasks if the project includes AI" : ""}.</div>`; return; }
  const open = S.aiOpen || (S.aiOpen = {});
  el.innerHTML = `
    <div class="kpis">
      <div class="kpi"><div class="label">AI effort</div><div class="value">${fmt(ai.effort_days)} <span class="small muted">PD</span></div><div class="sub">${Math.round(ai.share_of_delivery * 100)}% of delivery effort · ${ai.task_count} tasks</div></div>
      <div class="kpi"><div class="label">With PM and contingency</div><div class="value">${fmt(ai.loaded_days)} <span class="small muted">PD</span></div><div class="sub">${fmt(ai.loaded_hours, 0)} hours · of ${fmt(ai.project_total)} PD project total</div></div>
      <div class="kpi"><div class="label">AI work runs</div><div class="value" style="font-size:19px">${esc(ai.start_date)}<br>${esc(ai.end_date)}</div><div class="sub">version ${S.estimate.version} of the estimate</div></div>
      <div class="kpi"><div class="label">Average AI team</div><div class="value">${fmt(ai.average_people, 2)}</div><div class="sub">people across the AI window</div></div>
    </div>
    <div class="card"><div class="card-head"><h3>AI plan by domain</h3><span class="hint">Click a domain below for its tasks</span></div>
      <div class="gantt">${ai.domains.map((d) => `<div class="g-row"><span>${esc(d.name)} <span class="muted">(${fmt(d.effort_days)} PD)</span></span>
        <div class="g-track"><div class="g-bar" title="${esc(d.start_date)} to ${esc(d.end_date)}" style="left:${(d.start_day / total) * 100}%;width:${Math.max(0.6, ((d.end_day - d.start_day) / total) * 100)}%"></div></div></div>`).join("")}</div>
      <p class="hint">The AI workstream is the work led by your AI engineering, MLOps and Responsible AI roles, plus the AI-specific tasks other roles lead. It is part of the estimate total, not an addition to it.</p></div>
    ${ai.domains.map((d) => `<div class="card"><div class="card-head" data-ai-dom="${d.key}" style="cursor:pointer"><h3>${open[d.key] ? "▾" : "▸"} ${esc(d.name)}</h3>
        <span class="hint">${fmt(d.effort_days)} PD (${Math.round(d.share_of_ai * 100)}% of AI effort) · ${esc(d.start_date)} to ${esc(d.end_date)} · about ${fmt(d.average_people, 2)} people · ${d.roles.map((x) => `${esc(x.role)} ${fmt(x.days)}`).join(", ")}</span></div>
      <p class="small"><b>Outcome:</b> ${esc(d.outcome)}</p>
      ${open[d.key] ? `<div class="table-wrap"><table><thead><tr><th>Task</th><th>Lead</th><th>Support</th><th class="num">PD</th><th class="num">Hours</th></tr></thead><tbody>
        ${d.tasks.map((t) => `<tr><td>${esc(t.task_id || "")} ${esc(t.task)}${t.source !== "Library" ? ` <span class="badge">added for this project</span>` : ""}</td><td>${esc(t.primary_role)}</td><td class="small">${esc(t.support_roles.join(", "))}</td>
          <td class="num"><b>${fmt(t.effort_days)}</b></td><td class="num">${fmt(t.effort_hours, 0)}</td></tr>`).join("")}</tbody></table></div>` : ""}</div>`).join("")}
    <div class="card"><h3>AI team</h3><table><thead><tr><th>Role</th><th class="num">Task days</th><th class="num">With PM and contingency</th><th></th></tr></thead><tbody>
      ${ai.roles.map((x) => `<tr><td>${esc(x.title)}</td><td class="num">${fmt(x.days)}</td><td class="num">${fmt(x.loaded_days)}</td><td class="small muted">${x.lead ? "core AI role" : "supports AI tasks"}</td></tr>`).join("")}</tbody></table></div>
    <div class="card"><h3>AI milestones</h3><table><thead><tr><th>Date</th><th>Milestone</th><th>What is in place</th></tr></thead><tbody>
      ${ai.milestones.map((x) => `<tr><td style="white-space:nowrap">${esc(x.date)}</td><td>${esc(x.name)}</td><td class="small">${esc(x.outcome)}</td></tr>`).join("")}</tbody></table>
      <p class="hint">The Excel export of the estimate has the same detail on the "AI workstream" sheet.</p></div>`;
  el.querySelectorAll("[data-ai-dom]").forEach((h) => (h.onclick = () => { open[h.dataset.aiDom] = !open[h.dataset.aiDom]; tabAI(el); }));
}

// ------------------------------------------------------------------ Non-AI workstream tab
function tabNonAI(el) {
  if (!S.estimate) { el.innerHTML = `<div class="card">No estimate yet.</div>`; return; }
  const r = S.estimate.result, ws = r.non_ai_workstream, total = r.schedule.resolved_working_days;
  if (!ws || !ws.domains.length) { el.innerHTML = `<div class="card">This estimate has no Non-AI delivery tasks.</div>`; return; }
  const open = S.nonAiOpen || (S.nonAiOpen = {});
  el.innerHTML = `
    <div class="kpis">
      <div class="kpi"><div class="label">Non-AI effort</div><div class="value">${fmt(ws.effort_days)} <span class="small muted">PD</span></div><div class="sub">${Math.round(ws.share_of_delivery * 100)}% of delivery effort · ${ws.task_count} tasks</div></div>
      <div class="kpi"><div class="label">With PM and contingency</div><div class="value">${fmt(ws.loaded_days)} <span class="small muted">PD</span></div><div class="sub">${fmt(ws.loaded_hours, 0)} hours · of ${fmt(ws.project_total)} PD project total</div></div>
      <div class="kpi"><div class="label">Non-AI work runs</div><div class="value" style="font-size:19px">${esc(ws.start_date)}<br>${esc(ws.end_date)}</div><div class="sub">version ${S.estimate.version} of the estimate</div></div>
      <div class="kpi"><div class="label">Average Non-AI team</div><div class="value">${fmt(ws.average_people, 2)}</div><div class="sub">people across the Non-AI window</div></div>
    </div>
    <div class="card"><div class="card-head"><h3>Non-AI plan by domain</h3><span class="hint">Click a domain below for its tasks</span></div>
      <div class="gantt">${ws.domains.map((d) => `<div class="g-row"><span>${esc(d.name)} <span class="muted">(${fmt(d.effort_days)} PD)</span></span>
        <div class="g-track"><div class="g-bar" title="${esc(d.start_date)} to ${esc(d.end_date)}" style="left:${(d.start_day / total) * 100}%;width:${Math.max(0.6, ((d.end_day - d.start_day) / total) * 100)}%"></div></div></div>`).join("")}</div>
      <p class="hint">The Non-AI workstream covers all delivery tasks outside the AI workstream (discovery, architecture, data pipelines, application/APIs/UI, integrations, security, QA, deployment and documentation). AI + Non-AI = 100% of delivery effort.</p></div>
    ${ws.domains.map((d) => `<div class="card"><div class="card-head" data-nonai-dom="${d.key}" style="cursor:pointer"><h3>${open[d.key] ? "▾" : "▸"} ${esc(d.name)}</h3>
        <span class="hint">${fmt(d.effort_days)} PD (${Math.round(d.share_of_non_ai * 100)}% of Non-AI effort) · ${esc(d.start_date)} to ${esc(d.end_date)} · about ${fmt(d.average_people, 2)} people · ${d.roles.map((x) => `${esc(x.role)} ${fmt(x.days)}`).join(", ")}</span></div>
      <p class="small"><b>Outcome:</b> ${esc(d.outcome)}</p>
      ${open[d.key] ? `<div class="table-wrap"><table><thead><tr><th>Task</th><th>Lead</th><th>Support</th><th class="num">PD</th><th class="num">Hours</th></tr></thead><tbody>
        ${d.tasks.map((t) => `<tr><td>${esc(t.task_id || "")} ${esc(t.task)}${t.source !== "Library" ? ` <span class="badge">added for this project</span>` : ""}</td><td>${esc(t.primary_role)}</td><td class="small">${esc(t.support_roles.join(", "))}</td>
          <td class="num"><b>${fmt(t.effort_days)}</b></td><td class="num">${fmt(t.effort_hours, 0)}</td></tr>`).join("")}</tbody></table></div>` : ""}</div>`).join("")}
    <div class="card"><h3>Non-AI team</h3><table><thead><tr><th>Role</th><th class="num">Task days</th><th class="num">With PM and contingency</th><th></th></tr></thead><tbody>
      ${ws.roles.map((x) => `<tr><td>${esc(x.title)}</td><td class="num">${fmt(x.days)}</td><td class="num">${fmt(x.loaded_days)}</td><td class="small muted">${x.lead ? "core delivery role" : "supports Non-AI tasks"}</td></tr>`).join("")}</tbody></table></div>
    <div class="card"><h3>Non-AI milestones</h3><table><thead><tr><th>Date</th><th>Milestone</th><th>What is in place</th></tr></thead><tbody>
      ${ws.milestones.map((x) => `<tr><td style="white-space:nowrap">${esc(x.date)}</td><td>${esc(x.name)}</td><td class="small">${esc(x.outcome)}</td></tr>`).join("")}</tbody></table></div>`;
  el.querySelectorAll("[data-nonai-dom]").forEach((h) => (h.onclick = () => { open[h.dataset.nonaiDom] = !open[h.dataset.nonaiDom]; tabNonAI(el); }));
}

// ------------------------------------------------------------------ questions and assumptions (step 2)
const ASM_ORIGIN = { document: "Stated in the client's material", clarification: "Unanswered question", closure: "Gap in the material", manual: "Added by you" };
function paramInput(f) {
  const spec = S.st.profile_fields[f], cur = S.st.profile[f] || {}, opts = S.st.profile_options[f] || spec.options, val = cur.value ?? "";
  if (opts) return `<select data-ap="${f}">${opts.map((o) => `<option ${String(o) === String(val) ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  return `<input data-ap="${f}" type="${spec.type === "number" ? "number" : spec.type === "date" ? "date" : "text"}" ${spec.type === "number" ? 'min="0" step="any"' : ""} value="${esc(val)}">`;
}
function tabQuestions(el) {
  const st = S.st, reqOf = (id) => st.requirements.find((r) => r.id === id) || {};
  if (!st.requirements.length) { el.innerHTML = `<div class="card">Add the client's requirements first (step 1). The questions and assumptions appear here.</div>`; return; }
  const PRIO = ["Blocker", "High", "Medium", "Low"], prioBadge = (p) => p ? `<span class="badge ${p === "Blocker" ? "bad" : p === "High" ? "warn" : ""}">${esc(p)}</span>` : "";
  const owners = st.question_owners, open = st.client_questions.filter((q) => q.status === "open").sort((a, b) => PRIO.indexOf(a.priority) - PRIO.indexOf(b.priority));
  const nBlock = open.filter((q) => q.priority === "Blocker").length;
  const closed = st.client_questions.filter((q) => q.status !== "open");
  const asm = st.assumptions.filter((a) => a.status !== "rejected"), params = st.assumed_parameters;
  el.innerHTML = `
    <div class="card row"><div><b>${open.length} open question(s)${nBlock ? ` (${nBlock} Blocker)` : ""} · ${asm.length + params.length} assumption(s)</b>
      <div class="hint">The estimate is already calculated on the assumptions below. Answer a question, or change or remove an assumption that is not valid, and the estimate is recalculated.</div></div>
      <span class="spacer"></span>${busyHtml()}
      ${open.length || params.length ? `<button class="btn" id="accept-all" ${S.busy ? "disabled" : ""} title="Keeps every assumption as it is, so the estimate can be marked as final">Accept all as they are</button>` : ""}
      <button class="btn primary" data-go-est>See the estimate →</button></div>

    <div class="card"><div class="card-head"><div><h3>Open questions (${open.length})</h3><span class="hint">What the client's material does not say, most important first. Until answered, the estimate uses the assumption shown under each question. Blocker questions need an answer, or their assumption accepted, before the solution is written.</span></div>
      <div class="row">${open.length ? `<button class="btn sm" data-docx="">Word</button><button class="btn sm" data-xls="">Excel</button>
        <button class="btn sm" data-paste="">Paste a reply</button><button class="btn sm" data-sheet="">Upload filled Excel</button>` : ""}<input type="file" id="sheet-file" class="hidden" accept=".xlsx,.xlsm"></div></div>
      ${open.length ? `<table><thead><tr><th>Req</th><th style="width:86px">Priority</th><th>Question</th><th style="width:140px">Who can answer</th><th style="width:34%">Your answer</th></tr></thead><tbody>
      ${open.map((q) => { const r = reqOf(q.requirement_id), o = q.owner || "client_business"; return `<tr><td class="mono" title="${esc(r.title)}">${esc(r.ref)}</td>
        <td>${prioBadge(q.priority)}<div class="hint">${esc(q.category || "")}</div></td>
        <td>${esc(q.question)}${q.why ? `<div class="hint">Why it matters: ${esc(q.why)}</div>` : ""}${q.assumption_if_unknown ? `<div class="hint">Assumed until answered: <i>${esc(q.assumption_if_unknown)}</i></div>` : ""}</td>
        <td><select data-owner="${esc(q.id)}">${Object.keys(owners).map((k) => `<option value="${k}" ${k === o ? "selected" : ""}>${esc(OWNER_SHORT[k])}</option>`).join("")}</select></td>
        <td><textarea rows="2" data-cqa="${esc(q.id)}" placeholder="Type the answer">${esc((S.draft || {})[q.id] || "")}</textarea>
          ${(q.options || []).length ? `<div class="chips">${q.options.map((x) => `<span class="chip" data-fill="${esc(q.id)}" data-v="${esc(x)}">${esc(x)}</span>`).join("")}</div>` : ""}</td></tr>`; }).join("")}
      </tbody></table><div class="row" style="margin-top:10px"><span class="hint">Answer as many as you like. Unanswered ones stay open.</span><span class="spacer"></span>
        <button class="btn primary" id="save-answers" ${S.busy ? "disabled" : ""}>Save answers and recalculate</button></div>` : `<p class="muted">No open questions.</p>`}</div>

    <div class="card"><div class="card-head"><div><h3>Assumptions the estimate is built on (${asm.length + params.length})</h3><span class="hint">Change one to say what is true instead, or remove one that is not valid. The estimate is recalculated each time.</span></div>
      <button class="btn sm" id="add-asm">+ Add assumption</button></div>
      <table><thead><tr><th>Req</th><th>Assumption</th><th>Where it comes from</th><th style="width:210px"></th></tr></thead><tbody>
      ${params.map((p) => `<tr><td class="mono">Project</td><td><b>${esc(p.label)}</b><div style="max-width:320px;margin-top:4px">${paramInput(p.field)}</div></td><td class="small">${p.basis ? esc(p.basis) : "Typical value, used because the material does not give one"}</td>
        <td><div class="row" style="justify-content:flex-end"><button class="btn sm primary" data-apsave="${esc(p.field)}">Use this value</button></div></td></tr>`).join("")}
      ${asm.map((a) => `<tr><td class="mono">${esc(reqOf(a.requirement_id).ref || "Project")}</td><td>${esc(a.text)}</td><td class="small">${esc(ASM_ORIGIN[a.origin] || a.origin)}</td>
        <td><div class="row" style="justify-content:flex-end"><button class="btn sm" data-chasm="${esc(a.id)}">Change</button><button class="btn sm ghost danger" data-rmasm="${esc(a.id)}">Remove</button></div></td></tr>`).join("")}
      ${!asm.length && !params.length ? `<tr><td colspan="4" class="muted">None.</td></tr>` : ""}
      </tbody></table></div>

    ${closed.length ? `<div class="card"><details><summary><b>Resolved questions (${closed.length})</b></summary><table><thead><tr><th>Req</th><th>Priority</th><th>Question</th><th>Outcome</th></tr></thead><tbody>
      ${closed.map((q) => `<tr><td class="mono">${esc(reqOf(q.requirement_id).ref)}</td><td>${prioBadge(q.priority)}</td><td>${esc(q.question)}</td>
        <td>${q.status === "answered" ? `<span class="badge ok">answered</span> ${esc(q.answer)}` : `<span class="badge warn">assumed</span> ${esc(q.assumption_if_unknown)}`}</td></tr>`).join("")}
      </tbody></table></details></div>` : ""}
    ${workbookCard()}`;
  const fname = (ext) => `${st.project.name} - open questions.${ext}`;
  el.querySelectorAll("[data-go-est]").forEach((b) => (b.onclick = () => goTab("estimate", "parameters")));
  el.querySelectorAll("[data-docx]").forEach((b) => (b.onclick = () => download(`${P()}/client-questions.docx`, fname("docx"))));
  el.querySelectorAll("[data-xls]").forEach((b) => (b.onclick = () => download(`${P()}/open-questions.xlsx`, fname("xlsx"))));
  S.draft = S.draft || {};
  el.querySelectorAll("[data-cqa]").forEach((ta) => (ta.oninput = () => { S.draft[ta.dataset.cqa] = ta.value; }));
  el.querySelectorAll("[data-fill]").forEach((c) => (c.onclick = () => { const ta = el.querySelector(`[data-cqa="${c.dataset.fill}"]`); ta.value = c.dataset.v; S.draft[c.dataset.fill] = c.dataset.v; ta.focus(); }));
  el.querySelectorAll("[data-owner]").forEach((sel) => (sel.onchange = async () => { try { await api("PATCH", `${P()}/client-questions/${sel.dataset.owner}`, { owner: sel.value }); await loadProject(); } catch (e) { toast(e.message, true); } }));
  const sa = $("save-answers"); if (sa) sa.onclick = () => {
    const items = [...el.querySelectorAll("[data-cqa]")].map((ta) => ({ question_id: ta.dataset.cqa, answer: ta.value.trim() })).filter((x) => x.answer);
    if (!items.length) return toast("Type at least one answer first.", true);
    run("Saving the answers...", async () => { await api("POST", P() + "/open-questions/answers", { items, source: "typed" }); S.draft = {}; await recalc(); });
  };
  const acc = $("accept-all"); if (acc) acc.onclick = () => {
    if (!confirm("Keep every assumption as it is? Open questions take the assumption shown under them and typical values are confirmed. You can still change or remove any of them later.")) return;
    run("Saving...", async () => { await api("POST", P() + "/assumptions/accept-all"); await recalc(); });
  };
  el.querySelectorAll("[data-apsave]").forEach((b) => (b.onclick = () => {
    const f = b.dataset.apsave, v = el.querySelector(`[data-ap="${f}"]`).value;
    run("Saving...", async () => { await api("PATCH", P() + "/profile", { [f]: v }); await recalc(); });
  }));
  el.querySelectorAll("[data-chasm]").forEach((b) => (b.onclick = () => { const a = asm.find((x) => x.id === b.dataset.chasm);
    modal(`<form><h3>Change this assumption</h3><p class="small">Assumed now: <i>${esc(a.text)}</i></p>
      <label>What is true instead<textarea name="text" rows="4" required minlength="2"></textarea></label>
      <p class="hint">Your statement replaces the assumption and is treated as the answer. The AI re-checks the requirement and the estimate is recalculated.</p>
      <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save and recalculate</button></div></form>`,
      async (f) => { await api("POST", `${P()}/assumptions/${a.id}/replace`, { text: f.text }); setTimeout(() => run("Recalculating...", () => recalc()), 0); }); }));
  el.querySelectorAll("[data-rmasm]").forEach((b) => (b.onclick = () => {
    if (!confirm("Remove this assumption? Its question becomes open again and the estimate is recalculated without it.")) return;
    run("Removing...", async () => { await api("POST", `${P()}/assumptions/${b.dataset.rmasm}/remove`); await recalc(); });
  }));
  const add = $("add-asm"); if (add) add.onclick = () => modal(`<form><h3>Add assumption</h3><label>Assumption<textarea name="text" rows="4" required></textarea></label>
    <p class="hint">It is listed in the Excel workbook and the PDF report.</p>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Add and recalculate</button></div></form>`,
    async (f) => { await api("POST", P() + "/assumptions", f); setTimeout(() => run("Recalculating...", () => recalc()), 0); });
  el.querySelectorAll("[data-paste]").forEach((b) => (b.onclick = () => pasteReply("")));
  const file = $("sheet-file");
  el.querySelectorAll("[data-sheet]").forEach((b) => (b.onclick = () => file.click()));
  if (file) file.onchange = () => { const f = file.files[0]; if (!f) return; run(`Reading ${f.name}...`, async () => {
    const fd = new FormData(); fd.append("file", f);
    const r = await api("POST", P() + "/open-questions/import", fd); await afterAnswers(r);
  }); };
}
function workbookCard() {
  const w = (S.st.extras || {}).workbook || {}, qs = w.questions || [], as = w.assumptions || [];
  if (!qs.length && !as.length) return "";
  const answered = qs.filter((q) => q.answer).length, approved = as.filter((a) => a.status === "Approve").length;
  return `<div class="card"><div class="card-head"><div><h3>Already in the workbook</h3><span class="hint">${esc(w.filename)} came with its own questions and assumptions. They are kept as they are, the answers are used as client material, and they are listed in the Excel file.</span></div></div>
    ${qs.length ? `<details><summary><b>Questions in the workbook (${qs.length}, ${answered} answered)</b></summary><div class="table-wrap"><table class="small"><thead><tr><th>ID</th><th>Category</th><th>Question</th><th>Who should answer</th><th>Priority</th><th>Answer</th></tr></thead><tbody>
      ${qs.map((q) => `<tr><td class="mono">${esc(q.id)}</td><td>${esc(q.category)}</td><td>${esc(q.question)}${q.why ? `<div class="hint">Why it matters: ${esc(q.why)}</div>` : ""}</td><td>${esc(q.who)}</td>
        <td><span class="badge ${q.priority === "Blocker" ? "bad" : q.priority === "High" ? "warn" : ""}">${esc(q.priority)}</span></td><td>${q.answer ? esc(q.answer) : `<span class="muted">Not answered. Default: ${esc(q.default)}</span>`}</td></tr>`).join("")}</tbody></table></div></details>` : ""}
    ${as.length ? `<details><summary><b>Assumptions and prerequisites in the workbook (${as.length}, ${approved} approved)</b></summary><div class="table-wrap"><table class="small"><thead><tr><th>ID</th><th>Type</th><th>Category</th><th>Statement</th><th>Impact if wrong</th><th>Owner to confirm</th><th>Status</th></tr></thead><tbody>
      ${as.map((a) => `<tr><td class="mono">${esc(a.id)}</td><td>${esc(a.type)}</td><td>${esc(a.category)}</td><td>${esc(a.statement)}${a.correction ? `<div class="hint">Note: ${esc(a.correction)}</div>` : ""}</td><td>${esc(a.impact)}</td><td>${esc(a.owner)}</td>
        <td><span class="badge ${a.status === "Approve" ? "ok" : a.status === "Reject" ? "bad" : "warn"}">${esc(a.status || "not reviewed")}</span></td></tr>`).join("")}</tbody></table></div></details>` : ""}</div>`;
}
async function afterAnswers(r) {
  toast(`${r.applied} answer(s) recorded${r.skipped && r.skipped.length ? `, ${r.skipped.length} skipped` : ""}.`);
  if (S.busy) await recalc(); else await run("Recalculating...", () => recalc());
}
function pasteReply(owner) {
  const owners = S.st.question_owners;
  modal(`<form><h3>Paste a reply</h3><p class="hint">Paste the email, meeting notes or chat reply. The AI matches statements to open questions; you review every match before anything is saved.</p>
    <label>Reply text<textarea name="text" rows="12" required minlength="5"></textarea></label>
    <label>Match against<select name="owner"><option value="">All open questions</option>${Object.keys(owners).map((k) => `<option value="${k}" ${k === owner ? "selected" : ""}>${esc(owners[k])}</option>`).join("")}</select></label>
    <div class="row"><span class="spacer"></span><span id="match-busy"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Match answers</button></div></form>`,
    async (f) => {
      $("match-busy").innerHTML = `<span class="busy"><span class="spin"></span>AI is matching...</span>`;
      let m; try { m = await api("POST", P() + "/open-questions/match", f); } finally { const b = $("match-busy"); if (b) b.innerHTML = ""; }
      setTimeout(() => reviewMatches(m), 0);
    });
}
function reviewMatches(m) {
  if (!m.proposals.length) { toast("The AI found no answers to open questions in that text.", true); return; }
  modal(`<form class="wide"><h3>Confirm answers (${m.proposals.length})</h3>
    <p class="hint">Untick anything that is wrong and edit answers as needed. A red badge means the quoted text could not be found in the reply; check it carefully.</p>
    <div class="match-list">${m.proposals.map((p, i) => `<div class="match"><label class="match-h"><input type="checkbox" name="use${i}" checked><span><span class="mono">${esc(p.ref)}</span> ${esc(p.question)}</span></label>
      <textarea name="ans${i}" rows="2">${esc(p.answer)}</textarea>
      <div class="hint">${p.verified ? '<span class="badge ok">quote found</span>' : '<span class="badge bad">quote not found</span>'} “${esc(p.quote)}”</div></div>`).join("")}</div>
    ${m.unmatched_information.length ? `<div class="banner info"><b>Other information in the reply</b> (not tied to a question; add it to the requirements text if relevant):<ul>${m.unmatched_information.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    <div class="row"><span class="hint">${m.unmatched_questions} question(s) not answered by this reply stay open.</span><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save selected answers</button></div></form>`,
    async (f) => {
      const items = m.proposals.map((p, i) => f[`use${i}`] ? { question_id: p.question_id, answer: (f[`ans${i}`] || "").trim() } : null).filter((x) => x && x.answer);
      if (!items.length) throw new Error("Nothing selected.");
      const r = await api("POST", P() + "/open-questions/answers", { items, source: "reply" });
      await afterAnswers(r);
    });
}

// ------------------------------------------------------------------ activity tab
let activity = [];
async function loadActivity() { activity = await api("GET", P() + "/audit"); renderMain(); }
function tabActivity(el) {
  el.innerHTML = `<div class="card"><h3>Activity</h3><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Detail</th></tr></thead><tbody>
    ${activity.map((a) => `<tr><td class="small">${esc(a.created_at.replace("T", " ").slice(0, 19))}</td><td>${esc(a.username)}</td><td class="mono">${esc(a.action)}</td><td class="small">${esc(a.detail)}</td></tr>`).join("") || `<tr><td class="muted" colspan="4">Loading...</td></tr>`}
  </tbody></table></div>`;
}

// ------------------------------------------------------------------ evaluation
async function renderEvaluation(m) {
  m.innerHTML = `<div class="page-head"><div style="display:block"><h2>Evaluation</h2><div class="hint" style="margin-top:4px">Runs benchmark projects with known answers through this application and checks the results. Benchmark data is kept apart from client data.</div></div></div><div id="ev">Loading...</div>`;
  let data;
  try { data = await api("GET", "/api/admin/evaluation" + (S.evalRun ? `?run=${encodeURIComponent(S.evalRun)}` : "")); } catch (e) { $("ev").textContent = e.message; return; }
  const r = data.report, runs = data.runs || [];
  const short = (n) => n.split(" ")[0].slice(0, 5);
  const history = !runs.length ? "" : `<div class="card"><div class="card-head"><h3>Run history (${runs.length})</h3><span class="hint">Newest first. Click a run to see its detail below. "Change" compares with the earlier run of the same kind.</span></div>
    <div class="table-wrap"><table class="small"><thead><tr><th>Run</th><th>AI used</th><th>What changed</th><th>Projects</th><th class="num">Score</th><th class="num">Change</th><th class="num">Checks</th><th class="num">Failed</th>${(runs[0].categories || []).map((c) => `<th class="num" title="${esc(c.name)}">${esc(short(c.name))}</th>`).join("")}</tr></thead><tbody>
    ${runs.map((x, i) => { const before = runs.slice(i + 1).find((y) => y.mode === x.mode); const d = before ? x.overall - before.overall : null;
      const cat = Object.fromEntries((x.categories || []).map((c) => [c.name, c.score]));
      return `<tr class="click ${data.viewing === x.id ? "active" : ""}" data-run="${esc(x.id)}"><td style="white-space:nowrap">${esc((x.run_at || "").replace("T", " "))}</td>
        <td>${x.mode === "live AI" ? `<span class="badge info">real</span> ${esc(x.ai_model || "")}` : `<span class="badge">simulated</span>`}</td><td>${esc(x.label)}</td>
        <td>${x.projects.length === 5 ? "all 5" : esc(x.projects.join(", "))}</td><td class="num"><b>${fmt(x.overall, 1)}</b></td>
        <td class="num">${d === null ? "" : `<span style="color:${d > 0 ? "#10b981" : d < 0 ? "#ef4444" : "inherit"}">${d > 0 ? "+" : ""}${fmt(d, 1)}</span>`}</td>
        <td class="num">${x.checks_passed} / ${x.checks_total}</td><td class="num">${x.failed || ""}</td>
        ${(runs[0].categories || []).map((c) => `<td class="num">${cat[c.name] === undefined ? "" : fmt(cat[c.name], 0)}</td>`).join("")}</tr>`; }).join("")}</tbody></table></div></div>
    ${data.viewing && !data.is_newest ? `<div class="banner info">Showing the run of ${esc((r.run_at || "").replace("T", " "))}. <a id="ev-newest">Show the newest run</a></div>` : ""}`;
  const runBox = `<div class="card row"><div><b>Run the evaluation</b><div class="hint">Takes about three minutes with the simulated AI. With the configured AI provider it makes several hundred AI calls and takes longer.</div></div>
      <span class="spacer"></span><label class="row small" style="flex-direction:row;gap:6px"><input type="checkbox" id="ev-live" style="width:auto" ${S.llm.configured ? "" : "disabled"}> Use the shared default AI provider</label>
      <button class="btn primary" id="ev-run">Run evaluation</button></div>`;
  if (!r) { $("ev").innerHTML = runBox + `<div class="card muted">No evaluation has been run yet.</div>`; }
  else {
    const prev = r.previous, delta = prev ? r.overall - prev.overall : null;
    const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
    $("ev").innerHTML = runBox + history + `
    <div class="kpis">
      <div class="kpi"><div class="label">Overall score</div><div class="value ${r.overall >= 95 ? "green" : ""}">${fmt(r.overall, 1)}<span class="small muted"> / 100</span></div><div class="sub">${prev ? `previous run ${fmt(prev.overall, 1)} (${delta >= 0 ? "+" : ""}${fmt(delta, 1)})` : "first run"}</div></div>
      <div class="kpi"><div class="label">Checks passed</div><div class="value">${r.checks_passed}<span class="small muted"> / ${r.checks_total}</span></div><div class="sub">${r.failed.length} failed</div></div>
      <div class="kpi"><div class="label">Benchmark projects</div><div class="value">${r.cases.length}</div><div class="sub">${esc(r.mode)}</div></div>
      <div class="kpi"><div class="label">This run</div><div class="value" style="font-size:17px;margin-top:9px">${esc(r.run_at.replace("T", " "))}</div><div class="sub">${esc(r.label || "")}</div></div>
    </div>
    <div class="card"><div class="card-head"><h3>Score by area</h3><span class="hint">Engine ${esc(r.engine_version)} · model ${esc(r.model_version)}</span></div>
      <div class="table-wrap"><table><thead><tr><th>Area</th><th>Checks passed</th><th style="width:220px">Score</th><th>Weight</th></tr></thead><tbody>
      ${r.categories.map((c) => `<tr><td><b>${esc(c.name)}</b></td><td>${c.passed} / ${c.total}</td><td>${confBar(c.score / 100)}</td><td>${c.weight}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="card"><div class="card-head"><h3>Benchmark projects</h3><span class="hint">Synthetic briefs with details deliberately left out; the answer key says what should be asked</span></div>
      <div class="table-wrap"><table><thead><tr><th>Project</th><th>Tier</th><th>Requirements found</th><th>Gaps asked</th><th>False questions</th><th>Owner correct</th><th>Confidence before → after answers</th><th>Effort (person-days)</th><th>Range</th><th>Weeks</th><th>Avg team</th></tr></thead><tbody>
      ${r.cases.map((c) => { const f = c.first_pass, e = c.estimate || {}; return !f ? `<tr><td>${esc(c.case)}</td><td colspan="10" class="muted">did not complete</td></tr>` : `<tr>
        <td><b>${esc(c.client)}</b><div class="small muted">${esc(c.project)}</div></td><td>${esc(c.tier)}</td>
        <td>${f.requirements_found} / ${f.requirements_gold}${f.requirements_extra ? ` <span class="badge warn">+${f.requirements_extra} extra</span>` : ""}</td>
        <td>${f.gaps_asked} / ${f.gaps_gold}</td><td>${f.false_questions}</td><td>${f.owner_correct} / ${f.owner_total}</td>
        <td>${Math.round(100 * (f.project_confidence || 0))}% → ${Math.round(100 * (c.final_project_confidence || 0))}%</td>
        <td><b>${e.total_pd ?? "-"}</b></td><td>${e.low ?? "-"} – ${e.high ?? "-"}</td><td>${e.weeks ?? "-"}</td><td>${e.average_fte ?? "-"}</td></tr>`; }).join("")}</tbody></table></div></div>
    <div class="card"><div class="card-head"><h3>Failed checks (${r.failed.length})</h3></div>
      ${r.failed.length ? `<div class="table-wrap"><table><thead><tr><th>Area</th><th>Project</th><th>Check</th><th>What happened</th></tr></thead><tbody>
        ${r.failed.map((c) => `<tr><td>${esc(c.category)}</td><td class="small">${esc(c.case || "")}</td><td>${esc(c.name)}</td><td class="small muted">${esc(c.detail)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="banner ok" style="margin:0">Every check passed.</div>`}
      ${r.observations.length ? `<h4 style="margin:16px 0 6px">Observations (not scored)</h4><ul class="small">${r.observations.map((c) => `<li>${esc(c.name)}: ${esc(c.detail)}</li>`).join("")}</ul>` : ""}</div>
    <div class="card"><div class="card-head"><h3>What this does not measure</h3></div><ul class="small" style="margin:0;padding-left:18px">${r.limits.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`;
  }
  $("ev").querySelectorAll("[data-run]").forEach((row) => (row.onclick = () => { S.evalRun = row.dataset.run; renderEvaluation(m); }));
  const nw = $("ev-newest"); if (nw) nw.onclick = () => { S.evalRun = ""; renderEvaluation(m); };
  $("ev-run").onclick = async () => {
    const b = $("ev-run"); b.disabled = true; b.textContent = "Running..."; S.evalRun = "";
    try { await api("POST", "/api/admin/evaluation/run", { live: $("ev-live").checked }); toast("Evaluation finished"); } catch (e) { toast(e.message, true); }
    if (S.view === "evaluation") renderEvaluation(m);
  };
}

// ------------------------------------------------------------------ users
async function renderUsers(m) {
  m.innerHTML = `<div class="page-head"><h2>Users</h2></div><div id="usr">Loading...</div>`;
  let users;
  try { users = await api("GET", "/api/admin/users"); } catch (e) { $("usr").textContent = e.message; return; }
  $("usr").innerHTML = `<div class="card"><div class="card-head"><h3>Accounts (${users.length})</h3><span class="hint">People create their own account on the sign-in page as Solutions Architect. Administrators also manage the default settings.</span></div>
    <table><thead><tr><th>User name</th><th>Name</th><th>Role</th><th>Created</th><th></th></tr></thead><tbody>
    ${users.map((u) => `<tr><td>${esc(u.username)}${u.id === S.user.id ? ` <span class="badge">you</span>` : ""}${u.has_password ? "" : ` <span class="badge warn" title="Created before passwords existed. Its first sign-in sets the password: set one here if nobody uses it.">no password yet</span>`}</td>
      <td>${esc(u.display_name || "")}</td>
      <td><select data-urole="${esc(u.id)}" style="width:auto">${Object.entries(ROLE_LABEL).map(([k, l]) => `<option value="${k}" ${u.role === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></td>
      <td class="small">${esc((u.created_at || "").slice(0, 10))}</td>
      <td style="text-align:right"><button class="btn sm" data-upw="${esc(u.id)}" data-name="${esc(u.username)}">Set password</button></td></tr>`).join("")}</tbody></table></div>`;
  $("usr").querySelectorAll("[data-urole]").forEach((sel) => (sel.onchange = async () => {
    try { await api("PATCH", `/api/admin/users/${sel.dataset.urole}`, { role: sel.value }); toast("Role updated. It applies the next time they open the application."); if (sel.dataset.urole === S.user.id) await refreshMe(); }
    catch (e) { toast(e.message, true); }
    renderSidebar(); renderUsers(m);
  }));
  $("usr").querySelectorAll("[data-upw]").forEach((b) => (b.onclick = () => modal(`<form><h3>Set a password for ${esc(b.dataset.name)}</h3>
    <label>New password (at least 8 characters)<input name="password" type="password" required minlength="8" autocomplete="new-password"></label>
    <p class="hint">They are signed out everywhere. Give them the new password and ask them to change it after signing in.</p>
    <div class="row"><span class="spacer"></span><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Set password</button></div></form>`,
    async (f) => { await api("PATCH", `/api/admin/users/${b.dataset.upw}`, { password: f.password }); toast("Password set"); if (b.dataset.upw === S.user.id) signOut(); else renderUsers(m); })));
}

// ------------------------------------------------------------------ admin
const PROVIDERS = {
  google: [["google_api_key", "Gemini API key (leave empty to use the Google Cloud CLI sign-in)", "password"], ["google_model", "Model (e.g. gemini-2.5-flash)"],
    ["google_project", "Google Cloud project ID (CLI sign-in only)"], ["google_location", "Region (CLI sign-in only, e.g. us-central1)"]],
  azure: [["azure_endpoint", "Azure OpenAI endpoint (https://...openai.azure.com)"], ["azure_api_key", "API key", "password"], ["azure_deployment", "Deployment name"], ["azure_api_version", "API version"]],
  openai: [["openai_endpoint", "Endpoint (https://api.openai.com/v1 or compatible)"], ["openai_api_key", "API key", "password"], ["openai_model", "Model"]],
  aws: [["aws_region", "Region"], ["aws_access_key_id", "Access key id", "password"], ["aws_secret_access_key", "Secret access key", "password"], ["aws_model_id", "Bedrock model id"]],
};
async function renderProvider(m) {
  m.innerHTML = `<div class="page-head"><div style="display:block"><h2>AI provider</h2><div class="hint" style="margin-top:4px">The AI model that reads requirements and writes the questions for you. The estimate itself is calculated without AI.</div></div></div><div id="prv">Loading...</div>`;
  let cfg; try { cfg = await api("GET", "/api/llm"); } catch (e) { $("prv").textContent = e.message; return; }
  const s = cfg.settings, prov = (s.active_provider || "google").toLowerCase(), admin = S.user.role === "ADMIN";
  $("prv").innerHTML = `
    <div class="card"><div class="card-head"><h3>Your AI provider</h3><span class="pill ${cfg.status.configured ? (cfg.status.simulated ? "sim" : "ok") : "bad"}">${cfg.status.simulated ? "simulated AI" : cfg.status.configured ? `${esc(cfg.status.provider)} · ${esc(cfg.status.model)}` : "not configured"}</span></div>
      <p class="small">${cfg.own ? "You are using your own choice, saved for your account only." : cfg.real_configured ? "You have not chosen one, so the shared default is used. Change anything below and save to use your own." : "Choose a provider and save."}</p>
      <form id="llm-form" class="grid-form">
        <label>Provider<select name="active_provider">${Object.keys(PROVIDERS).map((p) => `<option value="${p}" ${p === prov ? "selected" : ""}>${{ google: "Google Gemini", azure: "Azure OpenAI", openai: "OpenAI / compatible", aws: "AWS Bedrock" }[p]}</option>`).join("")}</select></label>
        <div id="prov-fields" style="display:contents"></div>
      </form>
      ${admin ? `<label class="row small" style="flex-direction:row;gap:6px;margin-top:10px"><input type="checkbox" id="llm-shared" style="width:auto"> Also make this the shared default, for architects who have not chosen their own</label>` : ""}
      <div class="row" style="margin-top:12px"><button class="btn primary" id="llm-save">Save</button><button class="btn" id="llm-test">Save and test connection</button>
        ${cfg.own ? `<button class="btn ghost" id="llm-clear">Use the shared default instead</button>` : ""}<span id="llm-result" class="small"></span></div>
      <div id="llm-check"></div>
      <p class="hint">"Save and test connection" saves what is entered above for your account, then checks two things: that the provider answers, and that the model returns the structured reply the analysis needs. Keys are stored on the estimator's server for your account and are never sent back to the browser in full.</p></div>`;
  const renderProv = () => {
    const p = $("llm-form").active_provider.value;
    $("prov-fields").innerHTML = PROVIDERS[p].map(([k, l, t]) => `<label>${esc(l)}<input name="${k}" type="${t || "text"}" value="${esc(s[k] || "")}" autocomplete="off"></label>`).join("");
  };
  renderProv(); $("llm-form").active_provider.onchange = renderProv;
  const body = () => ({ ...Object.fromEntries(new FormData($("llm-form"))), shared_default: !!($("llm-shared") && $("llm-shared").checked) });
  $("llm-save").onclick = async () => {
    try { const r = await api("PUT", "/api/llm", body()); S.llm = r.status; renderTop(); toast("AI provider saved"); renderProvider(m); } catch (e) { toast(e.message, true); }
  };
  $("llm-test").onclick = async () => {
    $("llm-result").innerHTML = `<span class="busy"><span class="spin"></span>Testing...</span>`;
    try {
      await api("PUT", "/api/llm", body());
      const r = await api("POST", "/api/llm/test");
      $("llm-result").innerHTML = "";
      $("llm-check").innerHTML = `<div class="banner ${r.success ? "ok" : "warn"}" style="margin-top:12px"><b>${esc(r.message || r.error)}</b>
        ${(r.steps || []).map((x) => `<div class="small" style="margin-top:4px">${x.ok ? "✓" : "✗"} ${esc(x.step)}: ${esc(x.detail || "")}</div>`).join("")}</div>`;
      await refreshMe();
    } catch (e) { $("llm-result").textContent = e.message; }
  };
  const cl = $("llm-clear"); if (cl) cl.onclick = async () => { try { const r = await api("DELETE", "/api/llm"); S.llm = r.status; renderTop(); renderProvider(m); } catch (e) { toast(e.message, true); } };
}
async function renderAdmin(m) {
  m.innerHTML = `<div class="page-head"><div style="display:block"><h2>Default settings</h2><div class="hint" style="margin-top:4px">The standing data every estimate uses: working time, public holidays, day rates and the estimation factors.</div></div>${busyHtml()}</div><div id="adm">Loading...</div>`;
  let llmCfg, model;
  try { [llmCfg, model] = await Promise.all([api("GET", "/api/admin/simulated-ai"), api("GET", "/api/admin/model")]); }
  catch (e) { $("adm").textContent = e.message; return; }
  const cfg = model.config, rc = model.rate_card;
  const TIME = [["hours_per_day", "Working hours per day"], ["working_days_per_week", "Working days per week"], ["productive_utilisation", "Productive share of working time (1 = all)"], ["leave_and_buffer", "Default leave and buffer (fraction; a project can set its own)"]];
  const CFG = [["contingency", "Contingency (fraction)"], ["pm_overhead", "PM overhead (fraction)"], ["phase_overlap", "Phase overlap (0 = waterfall)"],
    ["max_fte_per_role", "Max FTE per role"],
    ["max_ramp_per_week", "Max team ramp per week"], ["min_fte_granularity", "FTE granularity"], ["confidence_threshold", "Clarification confidence threshold"],
    ["max_rounds_per_requirement", "Max question rounds per requirement"], ["range_base_pct", "Range: base %"], ["range_per_assumption_pct", "Range: per assumption %"], ["range_cap_pct", "Range: cap %"]];
  $("adm").innerHTML = `
    <div class="card"><div class="card-head"><h3>Working time</h3><span class="hint">Used to turn effort into dates, hours and team size</span></div>
      <div class="grid-form">${TIME.map(([k, l]) => `<label>${esc(l)}<input type="number" step="any" data-cfg="${k}" value="${esc(cfg[k])}"></label>`).join("")}</div></div>
    <div class="card"><div class="card-head"><h3>Public holidays by region</h3><span class="hint">An estimate skips the holidays of the project's delivery location</span></div>
      <div class="row" style="gap:14px;align-items:flex-end;margin-bottom:10px"><label style="min-width:280px">Region<select id="hol-region">${Object.keys(model.calendars).map((g) => `<option>${esc(g)}</option>`).join("")}</select></label>
        <label style="min-width:220px">Add a region<input id="hol-new" placeholder="e.g. Germany"></label><button class="btn" id="hol-add">Add</button></div>
      <div style="margin-bottom:10px"><span class="hint">Days off each week in this region (no work is planned on them)</span>
        <div class="row" style="gap:14px;margin-top:4px">${["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((n, i) => `<label class="row" style="flex-direction:row;gap:5px"><input type="checkbox" data-wk="${i}" style="width:auto">${n}</label>`).join("")}</div></div>
      <label>Holidays, one per line: date (YYYY-MM-DD), a space, then the name<textarea id="hol-text" rows="9" class="mono"></textarea></label>
      <p class="hint">Saved with the button "Save settings" below.</p></div>
    <div class="card row"><div><b>Simulated AI for sample projects</b> <span class="pill ${llmCfg.simulated_enabled ? "sim" : "bad"}">${llmCfg.simulated_enabled ? "on" : "off"}</span>
      <div class="hint">Lets you try every feature without a provider key. It only understands the sample projects (samples/calder_energy and the evaluation benchmarks) because it works from their answer keys. It is used only by someone with no AI provider configured. Do not use it for real client documents.</div></div>
      <span class="spacer"></span><button class="btn" id="sim-toggle">${llmCfg.simulated_enabled ? "Switch off" : "Switch on"}</button></div>
    <div class="card"><div class="card-head"><h3>Cost and range</h3><span class="pill ${cfg.show_cost_and_range ? "ok" : "bad"}">${cfg.show_cost_and_range ? "shown" : "effort only"}</span></div>
      <label class="row" style="flex-direction:row;gap:8px"><input type="checkbox" id="show-cost" style="width:auto" ${cfg.show_cost_and_range ? "checked" : ""}> Show labour cost and a low-to-high range on estimates</label>
      <p class="hint">Off is how the reference workbook works: effort in person-days and hours only, on screen and in the Excel and PDF files. Switch it on only after real day rates are entered below. Saved with the button "Save settings".</p></div>
    <div class="card"><div class="card-head"><h3>Estimation factors and day rates</h3><span class="hint">Model ${esc(model.model_version)} · source ${esc(model.source || "")}${model.last_edited_by ? ` · last edited by ${esc(model.last_edited_by)}` : ""}</span></div>
      <div class="grid-form">${CFG.map(([k, l]) => `<label>${esc(l)}<input type="number" step="any" data-cfg="${k}" value="${esc(cfg[k])}"></label>`).join("")}</div>
      <h4 style="margin:18px 0 4px">Rate cards (day rates by delivery location)</h4>
      <p class="hint" style="margin:0 0 10px">An estimate uses the rate card of the project's delivery location. A location without its own card uses the default card, and the estimate says so.</p>
      <div class="row" style="margin-bottom:12px;gap:14px;align-items:flex-end">
        <label style="min-width:330px">Rate card for<select id="rc-region"></select></label>
        <label class="row" id="rc-own-wrap" style="flex-direction:row;gap:6px"><input type="checkbox" id="rc-own" style="width:auto"> This location has its own rate card</label></div>
      <div class="grid-form"><label>Currency<input id="rc-cur"></label>
        ${Object.entries(model.roles).map(([k, r]) => `<label>${esc(r.title)}<input type="number" step="any" min="0" data-rate="${k}"></label>`).join("")}</div>
      <label class="row" style="flex-direction:row;margin-top:10px"><input type="checkbox" id="rc-ph" style="width:auto"> This rate card is a placeholder (estimates warn that cost is not for quoting)</label>
      <div class="row" style="margin-top:12px"><button class="btn primary" id="model-save">Save settings</button><button class="btn danger" id="model-reset">Reset to workbook defaults</button></div></div>
    <div class="card"><details><summary>Advanced: edit the full estimation model (task library, tiers, calendars)</summary>
      <textarea id="model-json" rows="24" class="mono">${esc(JSON.stringify(model, null, 2))}</textarea>
      <button class="btn" id="json-save" style="margin-top:8px">Validate and save JSON</button></details></div>`;
  // holidays: one textarea per region, kept in `cals` until saved
  const cals = JSON.parse(JSON.stringify(model.calendars));
  let hreg = S.holRegion && cals[S.holRegion] ? S.holRegion : Object.keys(cals)[0];
  const holStore = () => {
    const out = [], bad = [];
    $("hol-text").value.split("\n").map((l) => l.trim()).filter(Boolean).forEach((l) => { const mm = l.match(/^(\d{4}-\d{2}-\d{2})\s+(.+)$/); if (mm) out.push({ date: mm[1], name: mm[2].trim() }); else bad.push(l); });
    cals[hreg].holidays = out.sort((a, b) => a.date.localeCompare(b.date));
    const off = wkBoxes().filter((b) => b.checked).map((b) => Number(b.dataset.wk));
    if (off.length < 7 && (cals[hreg].weekend || off.join() !== wkDefault().join())) cals[hreg].weekend = off;   // kept only once it differs from the standard week
    return bad;
  };
  const wkBoxes = () => [...document.querySelectorAll("[data-wk]")];
  const wkDefault = () => { const n = Number(cfg.working_days_per_week) || 5; return [0, 1, 2, 3, 4, 5, 6].filter((i) => i >= n); };
  const holShow = () => { $("hol-region").value = hreg; $("hol-text").value = (cals[hreg].holidays || []).map((h) => `${h.date} ${h.name}`).join("\n");
    const off = cals[hreg].weekend || wkDefault(); wkBoxes().forEach((b) => (b.checked = off.includes(Number(b.dataset.wk)))); };
  holShow();
  $("hol-region").onchange = () => { const bad = holStore(); if (bad.length) toast(`Not understood and left out: ${bad[0]}`, true); hreg = S.holRegion = $("hol-region").value; holShow(); };
  $("hol-add").onclick = () => { const n = $("hol-new").value.trim(); if (n.length < 2 || cals[n]) return toast("Give a new region name.", true);
    holStore(); cals[n] = { code: n.slice(0, 2).toUpperCase(), hours_per_day: cfg.hours_per_day, holidays: [] };
    $("hol-region").insertAdjacentHTML("beforeend", `<option>${esc(n)}</option>`); hreg = S.holRegion = n; $("hol-new").value = ""; holShow(); };
  $("sim-toggle").onclick = async () => {
    try { const r = await api("PUT", "/api/admin/simulated-ai", { enabled: !llmCfg.simulated_enabled }); toast(r.simulated_enabled ? "Simulated AI switched on" : "Simulated AI switched off"); await refreshMe(); renderAdmin(m); }
    catch (e) { toast(e.message, true); }
  };
  // rate cards: "" is the default card; every other key is a delivery location with its own card
  const cards = { "": JSON.parse(JSON.stringify(rc)), ...JSON.parse(JSON.stringify(model.rate_cards || {})) };
  let region = S.rcRegion && (S.rcRegion in model.calendars) ? S.rcRegion : "";
  const rcInputs = () => [...document.querySelectorAll("[data-rate]")];
  const rcStore = () => {   // keep what is on screen before switching location or saving
    if (region && !$("rc-own").checked) { delete cards[region]; return; }
    cards[region] = { currency: $("rc-cur").value.trim(), is_placeholder: $("rc-ph").checked, day_rates: Object.fromEntries(rcInputs().map((i) => [i.dataset.rate, Number(i.value)])) };
  };
  const rcShow = () => {
    $("rc-region").innerHTML = `<option value="">Default (any location without its own card) · ${esc(cards[""].currency)}</option>` +
      Object.keys(model.calendars).map((g) => `<option value="${esc(g)}" ${g === region ? "selected" : ""}>${esc(g)} · ${cards[g] ? esc(cards[g].currency) + ", own card" : "uses default"}</option>`).join("");
    const own = !region || !!cards[region], card = cards[region] || cards[""];
    $("rc-own-wrap").classList.toggle("hidden", !region); $("rc-own").checked = own;
    $("rc-cur").value = card.currency; $("rc-ph").checked = !!card.is_placeholder;
    rcInputs().forEach((i) => { i.value = card.day_rates[i.dataset.rate] ?? cards[""].day_rates[i.dataset.rate] ?? 0; i.disabled = !own; });
    $("rc-cur").disabled = !own; $("rc-ph").disabled = !own;
  };
  rcShow();
  $("rc-region").onchange = () => { rcStore(); region = S.rcRegion = $("rc-region").value; rcShow(); };
  $("rc-own").onchange = () => {
    if ($("rc-own").checked) cards[region] = JSON.parse(JSON.stringify(cards[""])); else delete cards[region];
    rcShow();
  };
  $("model-save").onclick = async () => {
    const mm = JSON.parse(JSON.stringify(model));
    document.querySelectorAll("[data-cfg]").forEach((i) => (mm.config[i.dataset.cfg] = Number(i.value)));
    mm.config.show_cost_and_range = $("show-cost").checked;
    rcStore();
    const bad = holStore(); if (bad.length) return toast(`Holiday line not understood: "${bad[0]}". Use YYYY-MM-DD, a space, then the name.`, true);
    mm.calendars = cals;
    mm.rate_card = cards[""]; mm.rate_cards = Object.fromEntries(Object.entries(cards).filter(([g]) => g));
    try { const r = await api("PUT", "/api/admin/model", mm); toast(`Saved as model ${r.model_version}`); renderAdmin(m); } catch (e) { toast(e.message, true); }
  };
  $("model-reset").onclick = async () => { if (!confirm("Discard all model edits and restore the workbook defaults?")) return; await api("POST", "/api/admin/model/reset"); toast("Model reset"); renderAdmin(m); };
  $("json-save").onclick = async () => {
    let mm; try { mm = JSON.parse($("model-json").value); } catch (e) { return toast("Invalid JSON: " + e.message, true); }
    try { const r = await api("PUT", "/api/admin/model", mm); toast(`Saved as model ${r.model_version}`); renderAdmin(m); } catch (e) { toast(e.message, true); }
  };
}

boot();
