App.pages.join = {
  catalog: [], detected: null, selected: new Set(), generated: null,
  init() {
    ["aj-ldb", "aj-rdb"].forEach((id) => App.$(id).addEventListener("change", () => { this.fillTables(id === "aj-ldb" ? "l" : "r"); this.resetFlow(); }));
    ["aj-lt", "aj-rt"].forEach((id) => App.$(id).addEventListener("change", () => this.resetFlow()));
    App.$("aj-detect").addEventListener("click", () => this.detect());
    App.$("aj-generate").addEventListener("click", () => this.generate());
    App.$("aj-open").addEventListener("click", () => { App.state.pending = { sql: this.generated.sql.replace(/;\s*$/, ""), provider: "all", run: true, source: "join_builder" }; App.go("query"); });
    App.$("aj-preview").addEventListener("click", () => this.preview());
    App.$("aj-copy").addEventListener("click", () => { navigator.clipboard.writeText(this.generated.sql).then(() => App.toast("SQL copied"), () => App.toast("Copy failed", "err")); });
    this.loadCatalog();
  },
  show() {},
  async loadCatalog() {
    try {
      this.catalog = (await App.get("/api/join/catalog")).databases;
      const opts = this.catalog.map((d) => `<option value="${d.key}" ${d.available ? "" : "disabled"}>${App.esc(d.label)}</option>`).join("");
      App.$("aj-ldb").innerHTML = opts; App.$("aj-rdb").innerHTML = opts;
      App.$("aj-ldb").value = "aws"; App.$("aj-rdb").value = "azure";
      this.fillTables("l", "ec2_instances"); this.fillTables("r", "cloud_accounts");
    } catch (e) { App.showError(App.$("aj-error"), e); }
  },
  fillTables(side, preferred) {
    const db = App.$(side === "l" ? "aj-ldb" : "aj-rdb").value, sel = App.$(side === "l" ? "aj-lt" : "aj-rt");
    const tables = (this.catalog.find((d) => d.key === db) || { tables: [] }).tables;
    sel.innerHTML = tables.map((t) => `<option value="${App.esc(t.name)}">${App.esc(t.name)} (${t.columns} columns)</option>`).join("");
    if (preferred && tables.some((t) => t.name === preferred)) sel.value = preferred;
  },
  step(n) { document.querySelectorAll("#aj-steps .s").forEach((s, i) => (s.className = "s " + (i < n ? "done" : i === n ? "cur" : ""))); },
  resetFlow() {
    this.detected = null; this.selected.clear(); this.generated = null; this.step(0);
    App.$("aj-rel-card").classList.add("d-none"); App.$("aj-gen-card").classList.add("d-none"); App.$("aj-out").classList.add("d-none"); App.$("aj-error").innerHTML = "";
  },
  args() { return { left_database: App.$("aj-ldb").value, left_table: App.$("aj-lt").value, right_database: App.$("aj-rdb").value, right_table: App.$("aj-rt").value }; },
  async detect() {
    this.resetFlow(); const btn = App.$("aj-detect"); btn.disabled = true;
    try {
      this.detected = await App.post("/api/join/detect", this.args());
      this.renderRels(); this.step(1);
    } catch (e) { App.showError(App.$("aj-error"), e); } finally { btn.disabled = false; }
  },
  renderRels() {
    const d = this.detected, box = App.$("aj-rels");
    App.$("aj-rel-card").classList.remove("d-none"); App.$("aj-note").textContent = d.note;
    if (!d.candidates.length) {
      box.innerHTML = `<div class="alert-x warn"><i class="bi bi-exclamation-triangle"></i><div><b>No likely relationship found.</b><div class="hint">These tables share no columns with similar names. You can still write the JOIN by hand in the SQL editor.</div></div></div>`;
      App.$("aj-gen-card").classList.add("d-none"); return;
    }
    const lv = { high: "ok", medium: "run", low: "idle" };
    box.innerHTML = d.candidates.map((c, i) => `<label class="rel" data-i="${i}"><input class="form-check-input mt-1" type="checkbox" aria-label="Use ${App.esc(c.left_column)} = ${App.esc(c.right_column)}">
      <div class="flex-grow-1"><div class="d-flex align-items-center gap-2 flex-wrap"><span class="pair">a.${App.esc(c.left_column)} = b.${App.esc(c.right_column)}</span>
        ${App.pill(c.level + " confidence", lv[c.level])} ${c.suggested ? App.pill("suggested", "aws") : ""} ${c.declared_fk ? App.pill("foreign key", "ok") : ""}
        <span class="note ms-auto"><span class="meter"><i style="width:${Math.round(c.confidence * 100)}%"></i></span>${Math.round(c.confidence * 100)}%</span></div>
        <ul>${c.reasons.map((r) => `<li>${App.esc(r)}</li>`).join("")}<li>${App.esc(c.cardinality)} · ${App.num(c.join_rows)} matching row pair${c.join_rows === 1 ? "" : "s"} in an INNER JOIN</li>${c.warnings.map((w) => `<li class="warn-line">${App.esc(w)}</li>`).join("")}</ul></div></label>`).join("");
    box.onchange = (ev) => {
      const row = ev.target.closest(".rel"); if (!row) return; const i = +row.dataset.i;
      ev.target.checked ? this.selected.add(i) : this.selected.delete(i); row.classList.toggle("sel", ev.target.checked);
      App.$("aj-gen-card").classList.toggle("d-none", this.selected.size === 0); this.step(this.selected.size ? 2 : 1);
    };
  },
  async generate() {
    const pairs = [...this.selected].map((i) => ({ left: this.detected.candidates[i].left_column, right: this.detected.candidates[i].right_column }));
    const btn = App.$("aj-generate"); btn.disabled = true;
    try {
      this.generated = await App.post("/api/join/generate", { ...this.args(), join_type: App.$("aj-type").value, pairs, limit: +App.$("aj-limit").value });
      App.$("aj-out").classList.remove("d-none"); App.$("aj-sql").textContent = this.generated.sql;
      App.$("aj-explain").textContent = this.generated.join_type + ": " + this.generated.explanation + (this.generated.cross_database ? " This query joins across aws.db and azure.db." : "");
      const v = this.generated.validation; App.$("aj-valid").innerHTML = App.pill(v.valid ? "validated" : "invalid: " + v.message, v.valid ? "ok" : "fail");
      App.$("aj-preview-box").innerHTML = "";
    } catch (e) { App.showError(App.$("aj-error"), e); } finally { btn.disabled = false; }
  },
  async preview() {
    const box = App.$("aj-preview-box"); box.innerHTML = App.spinner("Running preview…");
    try {
      const d = await App.post("/api/query/execute", { sql: this.generated.sql, provider: "all", source: "join_builder" });
      box.innerHTML = `<div class="note mb-1">${App.num(d.row_count)} rows in ${App.ms(d.duration_ms)}</div>` + (d.row_count ? App.resultTable(d.columns, d.rows.slice(0, 50)) : App.empty("inbox", "The JOIN returned no rows."));
    } catch (e) { App.showError(box, e); }
  },
};
