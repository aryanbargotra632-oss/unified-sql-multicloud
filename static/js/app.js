/* Core helpers shared by every page: API client, router, toasts, tables, chart defaults. */
const App = {
  pages: {}, state: { pending: null, lastExportId: null },
  colors: { aws: "#f47230", azure: "#257de0", violet: "#6a4ce2", aqua: "#00b894",
            good: "#0aac23", serious: "#f18a59", warning: "#fbb315", muted: "#94a3b8" },
  views: {
    overview:  ["Overview", "Multi-cloud infrastructure at a glance"],
    query:     ["SQL Query Editor", "One SQL interface over both cloud databases"],
    resources: ["Resource Explorer", "Browse every resource from AWS and Azure"],
    providers: ["Cloud Providers", "Simulated provider data sources"],
    join:      ["Auto JOIN Builder", "Generate JOIN queries without writing the syntax"],
    history:   ["Query History", "Everything you have run, saved locally"],
    benchmark: ["Query Benchmark", "Measure and compare query execution times"],
    settings:  ["Settings", "Preferences and server configuration"],
  },
};

/* ---------- utilities ---------- */
App.esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
App.num = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString());
App.ms = (n) => (n === null || n === undefined ? "–" : (n < 10 ? n.toFixed(2) : n < 100 ? n.toFixed(1) : Math.round(n)) + " ms");
App.$ = (id) => document.getElementById(id);
App.debounce = (fn, wait = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), wait); }; };
App.localTime = (iso) => { try { return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" }); } catch (e) { return iso; } };
App.spinner = (text = "Loading…") => `<div class="spinner-overlay"><span class="spinner-border spinner-border-sm"></span>${App.esc(text)}</div>`;
App.empty = (icon, text) => `<div class="empty"><i class="bi bi-${icon}"></i>${App.esc(text)}</div>`;

App.prefs = {
  defaults: { provider: "all", dialect: "duckdb", rows: 50 },
  get() { try { return Object.assign({}, this.defaults, JSON.parse(localStorage.getItem("mc-prefs") || "{}")); } catch (e) { return { ...this.defaults }; } },
  set(p) { try { localStorage.setItem("mc-prefs", JSON.stringify(p)); } catch (e) { /* storage unavailable */ } },
};

/* ---------- API ---------- */
class ApiError extends Error {
  constructor(info, status) { super(info.message || "Request failed"); this.info = info; this.status = status; }
}
App.ApiError = ApiError;
App.api = async function (method, url, body) {
  let res;
  try {
    res = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  } catch (e) {
    throw new ApiError({ code: "network", message: "Cannot reach the server.", hint: "Check that the application is still running, then try again." }, 0);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* non-JSON */ }
  if (!data || data.success === false) {
    throw new ApiError((data && data.error) || { code: "bad_response", message: "The server sent an unexpected response." }, res.status);
  }
  return data;
};
App.get = (u) => App.api("GET", u);
App.post = (u, b) => App.api("POST", u, b || {});

App.errorHtml = (err) => {
  const i = err.info || { message: err.message };
  return `<div class="alert-x err" role="alert"><i class="bi bi-exclamation-octagon"></i><div><b>${App.esc(i.message)}</b>` +
    (i.hint ? `<div class="hint">${App.esc(i.hint)}</div>` : "") +
    (i.code ? `<div class="hint mono" style="font-size:11.5px">error code: ${App.esc(i.code)}</div>` : "") + `</div></div>`;
};
App.showError = (el, err) => { el.innerHTML = App.errorHtml(err); };

/* ---------- toast / confirm ---------- */
App.toast = (msg, kind = "") => {
  const el = document.createElement("div");
  el.className = "toast-x " + kind;
  el.innerHTML = `<i class="bi bi-${kind === "err" ? "exclamation-circle" : "check-circle"}"></i><span>${App.esc(msg)}</span>`;
  App.$("toasts").appendChild(el);
  setTimeout(() => el.remove(), 3800);
};
App.confirm = (title, text, okLabel = "Confirm") => new Promise((resolve) => {
  const modalEl = App.$("confirm-modal");
  App.$("confirm-title").textContent = title; App.$("confirm-text").textContent = text; App.$("confirm-ok").textContent = okLabel;
  const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
  let done = false;
  const ok = () => { done = true; modal.hide(); resolve(true); };
  const hidden = () => { App.$("confirm-ok").removeEventListener("click", ok); if (!done) resolve(false); };
  App.$("confirm-ok").addEventListener("click", ok, { once: true });
  modalEl.addEventListener("hidden.bs.modal", hidden, { once: true });
  modal.show();
});

/* ---------- table rendering ---------- */
App.cell = (v) => {
  if (v === null || v === undefined) return '<span class="null">NULL</span>';
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") return App.esc(Number.isInteger(v) ? v.toLocaleString() : String(v));
  return App.esc(typeof v === "object" ? JSON.stringify(v) : v);
};
App.resultTable = (columns, rows, startIndex = 0) => {
  const numeric = columns.map((_, c) => rows.length && rows.every((r) => r[c] === null || typeof r[c] === "number"));
  const head = `<th class="idx">#</th>` + columns.map((c, i) => `<th class="${numeric[i] ? "num" : ""}">${App.esc(c)}</th>`).join("");
  const body = rows.map((r, n) => `<tr><td class="idx">${startIndex + n + 1}</td>` +
    r.map((v, i) => `<td class="${numeric[i] ? "num" : ""}" title="${App.esc(v === null ? "NULL" : v)}">${App.cell(v)}</td>`).join("") + "</tr>").join("");
  return `<div class="tbl-wrap"><table class="dt"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
};
App.pill = (text, kind) => `<span class="pill ${kind}">${App.esc(text)}</span>`;
App.statusPill = (s) => {
  const k = { running: "ok", active: "ok", available: "ok", stopped: "warn", pending: "run", updating: "run", terminated: "fail", archived: "idle" }[s] || "idle";
  return App.pill(s, k);
};
App.providerPill = (p) => App.pill(p, String(p).toLowerCase() === "aws" ? "aws" : "azure");

/* ---------- charts ---------- */
App.charts = {};
App.makeChart = (id, config) => {
  if (App.charts[id]) App.charts[id].destroy();
  const canvas = App.$(id);
  App.charts[id] = new Chart(canvas, config);
  return App.charts[id];
};
if (window.Chart) {
  Chart.defaults.font.family = '"Inter", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#475569";
  Chart.defaults.plugins.legend.display = false;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.plugins.tooltip.backgroundColor = "#0f172a";
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 8;
}
App.legend = (el, items) => {  // items: [{label,color,value?}]
  el.innerHTML = `<div class="legend-row">${items.map((i) => `<span><span class="sw" style="background:${i.color}"></span>${App.esc(i.label)}${i.value !== undefined ? ` <b>${App.num(i.value)}</b>` : ""}</span>`).join("")}</div>`;
};
App.tableView = (el, headers, rows) => {   // accessible data table behind each chart
  el.innerHTML = `<details class="table-view"><summary>View as table</summary><table class="dt"><thead><tr>${headers.map((h) => `<th>${App.esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${App.esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></details>`;
};
App.barStyle = { borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: false, maxBarThickness: 48 };
App.gridStyle = { color: "#eef1f6", drawTicks: false };

/* ---------- navigation ---------- */
App.go = (name) => { location.hash = "#/" + name; };
App.route = () => {
  const name = (location.hash.replace(/^#\//, "") || "overview").split("?")[0];
  const view = App.views[name] ? name : "overview";
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  document.querySelectorAll(".nav-link").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  App.$("page-title").textContent = App.views[view][0];
  App.$("page-crumb").textContent = App.views[view][1];
  document.title = App.views[view][0] + " · MultiCloud SQL";
  App.$("sidebar").classList.remove("open");
  const page = App.pages[view];
  if (page) {
    if (!page._ready && page.init) { page.init(); page._ready = true; }
    if (page.show) page.show();
  }
};
App.health = async () => {
  const dot = App.$("health-dot"), txt = App.$("health-text");
  try {
    const r = await fetch("/api/health"); const d = await r.json();
    dot.className = "dot " + (d.status === "ok" ? "ok" : "bad");
    txt.textContent = d.status === "ok" ? "Databases connected" : "Database problem";
    return d;
  } catch (e) { dot.className = "dot bad"; txt.textContent = "Server unreachable"; return null; }
};
