App.pages.settings = {
  init() {
    App.$("st-save").addEventListener("click", () => {
      App.prefs.set({ provider: App.$("st-provider").value, dialect: App.$("st-dialect").value, rows: +App.$("st-rows").value });
      App.toast("Preferences saved");
    });
    App.$("st-check").addEventListener("click", () => this.health());
  },
  async show() {
    const p = App.prefs.get();
    try {
      const { settings: s } = await App.get("/api/settings");
      App.$("st-dialect").innerHTML = s.dialects.map((d) => `<option>${d}</option>`).join("");
      App.$("st-provider").value = p.provider; App.$("st-dialect").value = p.dialect; App.$("st-rows").value = String(p.rows);
      const rows = [["Version", s.version], ["Environment", s.environment], ["Query timeout", s.query_timeout_seconds + " seconds"], ["Max rows per query", App.num(s.max_result_rows)],
        ["DuckDB memory limit", s.memory_limit], ["History kept", App.num(s.history_max_rows) + " queries"], ["Rate limit", s.rate_limit_per_minute ? s.rate_limit_per_minute + " requests / minute / IP" : "off"],
        ["DuckDB / SQLGlot", `${s.duckdb} / ${s.sqlglot}`], ["SQLite / Python", `${s.sqlite} / ${s.python}`], ["SQLite access mode", s.attach_mode], ["File access lock-down", s.lockdown ? "enabled" : "validator only"], ["Data folder", s.data_dir]];
      App.$("st-server").innerHTML = rows.map(([k, v]) => `<dt>${App.esc(k)}</dt><dd>${App.esc(v)}</dd>`).join("");
      this.attachNote = s.attach_reason;
    } catch (e) { App.showError(App.$("st-server"), e); }
    this.health();
  },
  async health() {
    const box = App.$("st-health"); box.innerHTML = App.spinner("Checking…");
    const d = await App.health();
    if (!d) { box.innerHTML = '<div class="alert-x err"><i class="bi bi-x-circle"></i><div><b>The server did not respond.</b></div></div>'; return; }
    box.innerHTML = Object.values(d.databases).map((x) => `<div class="d-flex align-items-center gap-2 mb-2">${App.pill(x.status, x.status === "connected" ? "ok" : "fail")}<span class="mono">${App.esc(x.file)}</span><span class="note ms-auto">${x.total_rows ?? "–"} rows · ${x.latency_ms ?? "–"} ms</span></div>`).join("") +
      `<div class="note mt-2">${App.esc(d.engine.attach_reason)}</div>`;
  },
};
