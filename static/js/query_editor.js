App.pages.query = {
  cm: null, result: null, page: 1, running: false,
  init() {
    const prefs = App.prefs.get();
    this.cm = CodeMirror.fromTextArea(App.$("q-sql"), { mode: "text/x-sql", lineNumbers: true, matchBrackets: true, autoCloseBrackets: true,
      indentWithTabs: false, tabSize: 2, extraKeys: { "Ctrl-Enter": () => this.run(), "Cmd-Enter": () => this.run() } });
    this.cm.setValue("SELECT provider, COUNT(*) AS total\nFROM resources\nGROUP BY provider;");
    App.$("q-provider").value = prefs.provider;
    App.$("q-run").addEventListener("click", () => this.run());
    App.$("q-clear").addEventListener("click", () => { this.cm.setValue(""); this.cm.focus(); this.reset(); });
    App.$("q-format").addEventListener("click", () => this.format());
    App.$("q-validate").addEventListener("click", () => this.validate());
    App.$("q-export").addEventListener("click", () => this.exportCsv());
    this.loadSamples(); this.loadSchema();
  },
  show() {
    this.cm.refresh();
    const p = App.state.pending;
    if (!p) return;
    App.state.pending = null;
    if (p.sql !== undefined) this.cm.setValue(p.sql);
    if (p.provider) App.$("q-provider").value = p.provider;
    if (p.result) { this.render(p.result); }
    else if (p.run) this.run(p.source || "editor");
  },
  scope() { return App.$("q-provider").value; },
  insert(text) { this.cm.replaceSelection(text); this.cm.focus(); },
  reset() {
    App.$("q-error").innerHTML = ""; App.$("q-result").innerHTML = App.empty("table", "Run a query to see results here.");
    App.$("q-result-sub").textContent = ""; App.$("q-chips").innerHTML = ""; App.$("q-export").disabled = true;
    this.setStatus("idle");
  },
  setStatus(kind, extra = {}) {
    const pills = { idle: ["idle", "circle", "Ready"], run: ["run", "hourglass-split", "Running…"], ok: ["ok", "check-circle-fill", "Success"], fail: ["fail", "x-circle-fill", "Failed"] }[kind];
    App.$("q-status").innerHTML = `<span class="pill ${pills[0]}"><i class="bi bi-${pills[1]}"></i>${pills[2]}</span>` +
      `<span>Execution time: <b>${extra.ms !== undefined ? App.ms(extra.ms) : "–"}</b></span>` +
      `<span>Records: <b>${extra.rows !== undefined ? App.num(extra.rows) : "–"}</b></span>` +
      (extra.type ? `<span>Query type: <b>${App.esc(extra.type)}</b></span>` : "") +
      (extra.scope ? `<span>Provider: <b>${App.esc(extra.scope)}</b></span>` : "");
  },
  async run(source = "editor") {
    if (this.running) return;
    const sql = this.cm.getValue();
    this.running = true; App.$("q-run").disabled = true;
    App.$("q-error").innerHTML = ""; this.setStatus("run");
    App.$("q-result").innerHTML = App.spinner("Running query…");
    try {
      const d = await App.post("/api/query/execute", { sql, provider: this.scope(), dialect: App.prefs.get().dialect, source });
      this.render(d);
    } catch (e) {
      App.showError(App.$("q-error"), e); this.setStatus("fail", { scope: this.scopeLabel() });
      App.$("q-result").innerHTML = App.empty("exclamation-triangle", "The query did not return a result.");
      App.$("q-result-sub").textContent = ""; App.$("q-chips").innerHTML = "";
    } finally { this.running = false; App.$("q-run").disabled = false; }
  },
  scopeLabel() { return App.$("q-provider").selectedOptions[0].textContent; },
  render(d) {
    this.result = d; this.page = 1;
    App.state.lastExportId = d.export_id;
    App.$("q-error").innerHTML = "";
    this.setStatus("ok", { ms: d.duration_ms, rows: d.row_count, type: d.query_type, scope: this.scopeLabel() });
    App.$("q-chips").innerHTML = (d.features || []).map((f) => `<span class="chip">${App.esc(f)}</span>`).join("");
    App.$("q-export").disabled = false;
    this.renderPage();
  },
  renderPage() {
    const d = this.result, per = App.prefs.get().rows, box = App.$("q-result");
    if (!d.row_count) {
      box.innerHTML = App.empty("inbox", "The query ran successfully but no records matched."); App.$("q-result-sub").textContent = "0 rows"; return;
    }
    const pages = Math.max(1, Math.ceil(d.row_count / per)); this.page = Math.min(this.page, pages);
    const start = (this.page - 1) * per, rows = d.rows.slice(start, start + per);
    App.$("q-result-sub").textContent = `${App.num(d.row_count)} row${d.row_count === 1 ? "" : "s"}${d.truncated ? " (limited to " + App.num(d.max_rows) + ")" : ""}`;
    box.innerHTML = (d.transpiled ? `<div class="note px-3 py-2">Translated from ${App.esc(d.dialect)} to DuckDB SQL before running.</div>` : "") +
      App.resultTable(d.columns, rows, start) +
      `<div class="pager"><span>Showing ${start + 1}–${start + rows.length} of ${App.num(d.row_count)}</span><span class="sp"></span>
       <button class="btn btn-ghost btn-sm" id="qr-prev" ${this.page <= 1 ? "disabled" : ""}><i class="bi bi-chevron-left me-0"></i></button>
       <span>Page ${this.page} / ${pages}</span>
       <button class="btn btn-ghost btn-sm" id="qr-next" ${this.page >= pages ? "disabled" : ""}><i class="bi bi-chevron-right me-0"></i></button></div>`;
    const prev = App.$("qr-prev"), next = App.$("qr-next");
    if (prev) prev.onclick = () => { this.page--; this.renderPage(); };
    if (next) next.onclick = () => { this.page++; this.renderPage(); };
  },
  async validate() {
    const box = App.$("q-error");
    try {
      const d = (await App.post("/api/query/validate", { sql: this.cm.getValue(), provider: this.scope(), dialect: App.prefs.get().dialect })).validation;
      box.innerHTML = `<div class="alert-x info"><i class="bi bi-shield-check"></i><div><b>Query is valid and read-only.</b><div class="hint">${App.esc(d.query_type)} · tables: ${App.esc(d.tables.join(", ") || "none")}${d.joins.length ? " · joins: " + App.esc(d.joins.join(", ")) : ""}</div></div></div>`;
    } catch (e) { App.showError(box, e); }
  },
  async format() {
    try { const d = await App.post("/api/query/format", { sql: this.cm.getValue(), dialect: App.prefs.get().dialect }); this.cm.setValue(d.sql); App.$("q-error").innerHTML = ""; }
    catch (e) { App.showError(App.$("q-error"), e); }
  },
  async exportCsv() {
    try {
      const res = await fetch("/api/query/export?id=" + encodeURIComponent(App.state.lastExportId || ""));
      if (!res.ok) { let m = "Export failed."; try { m = (await res.json()).error.message; } catch (e) { /* ignore */ } throw new Error(m); }
      const blob = await res.blob(); const cd = res.headers.get("Content-Disposition") || ""; const m = /filename="?([^";]+)/.exec(cd);
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = m ? m[1] : "query_result.csv";
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      App.toast("CSV downloaded");
    } catch (e) { App.toast(e.message, "err"); }
  },
  async loadSamples() {
    try {
      const d = await App.get("/api/query/samples"); this.samples = d.samples;
      const groups = {}; d.samples.forEach((s) => (groups[s.category] = groups[s.category] || []).push(s));
      App.$("q-samples").innerHTML = Object.entries(groups).map(([cat, list]) => `<li><h6 class="dropdown-header">${App.esc(cat)}</h6></li>` +
        list.map((s) => `<li><button class="dropdown-item" data-id="${App.esc(s.id)}">${App.esc(s.title)}<small>${App.esc(s.description)}</small></button></li>`).join("")).join("");
      App.$("q-samples").addEventListener("click", (ev) => {
        const b = ev.target.closest("[data-id]"); if (!b) return;
        const s = this.samples.find((x) => x.id === b.dataset.id);
        this.cm.setValue(s.sql); App.$("q-provider").value = s.provider; this.cm.focus();
      });
    } catch (e) { App.$("q-samples").innerHTML = `<li class="px-3 py-2 text-danger">Could not load samples</li>`; }
  },
  async loadSchema() {
    const box = App.$("schema-tree");
    try {
      const d = await App.get("/api/schema");
      const section = (title, tables, prefix) => `<div class="schema-sec">${App.esc(title)}</div>` + tables.map((t) =>
        `<div class="tbl"><button class="tbl-name" data-ins="${App.esc(prefix + t.name)}" title="Click to insert"><i class="bi bi-chevron-right caret"></i> ${App.esc(t.name)}</button><div class="cols">` +
        t.columns.map((c) => `<div class="col" data-ins="${App.esc(c.name)}" title="${App.esc(c.description || "")}"><span>${App.esc(c.name)}</span><span class="t">${App.esc(c.type)}</span></div>`).join("") + "</div></div>").join("");
      const uni = Object.entries(d.unified).map(([name, s]) => ({ name, columns: s.columns }));
      box.innerHTML = section("Unified tables", uni, "") + (d.native.aws ? section("AWS · aws.db", d.native.aws, "aws.") : "") + (d.native.azure ? section("Azure · azure.db", d.native.azure, "azure.") : "");
      box.addEventListener("click", (ev) => {
        const caret = ev.target.closest(".caret"), name = ev.target.closest(".tbl-name"), col = ev.target.closest(".col");
        if (name) { name.closest(".tbl").classList.toggle("open"); if (!caret) this.insert(name.dataset.ins); }
        else if (col) this.insert(col.dataset.ins);
      });
    } catch (e) { App.showError(box, e); }
  },
};
