App.pages.providers = {
  init() { App.$("pv-refresh").addEventListener("click", () => this.load()); },
  show() { this.load(); },
  card(p) {
    const ok = p.connectivity === "connected";
    return `<div class="card-x prov-card" data-key="${p.key}"><div class="head"><div class="prov-logo ${p.key}">${p.key === "aws" ? "AWS" : "Az"}</div>
      <div><h3 class="h5 mb-0">${App.esc(p.name)}</h3><div class="note">${App.esc(p.label)}</div></div>
      <span class="ms-auto">${App.pill(ok ? "Connected" : p.connectivity, ok ? "ok" : "fail")}</span></div>
      <div class="card-b"><dl class="kv mb-3">
        <dt>Database status</dt><dd>${App.esc(p.database_status)} <span class="note">(${App.esc(p.database_file)}, ${p.size_kb ?? "–"} KB)</span></dd>
        <dt>Total resources</dt><dd>${App.num(p.total_resources)}</dd>
        <dt>Connectivity</dt><dd>${App.esc(p.message || "–")} ${p.latency_ms !== undefined && p.latency_ms !== null ? `<span class="note">${p.latency_ms} ms</span>` : ""}</dd>
        <dt>Tables</dt><dd>${Object.entries(p.tables || {}).map(([t, n]) => `<span class="mono" style="font-size:12px">${App.esc(t)}</span> <span class="note">${n}</span>`).join("<br>")}</dd></dl>
        <button class="btn btn-primary btn-sm" data-test="${p.key}"><i class="bi bi-plug"></i>Test connection</button>
        <div class="mt-3" data-result></div></div></div>`;
  },
  async load() {
    const box = App.$("pv-cards");
    try {
      const d = await App.get("/api/providers");
      box.innerHTML = d.providers.map((p) => this.card(p)).join("");
      box.querySelectorAll("[data-test]").forEach((b) => b.addEventListener("click", () => this.test(b)));
      const s = await App.get("/api/schema");
      App.$("pv-mapping").innerHTML = s.mapping.map((m) => `<tr><td>${App.providerPill(m.provider)}</td><td class="mono">${App.esc(m.source_table)}</td><td>${App.esc(m.category)}</td></tr>`).join("");
    } catch (e) { App.showError(box, e); }
  },
  async test(btn) {
    const key = btn.dataset.test, out = btn.closest(".card-b").querySelector("[data-result]");
    btn.disabled = true; out.innerHTML = App.spinner("Testing connection…");
    try {
      const d = await App.post(`/api/providers/${key}/test`);
      out.innerHTML = `<div class="alert-x ${d.passed ? "info" : "err"}"><i class="bi bi-${d.passed ? "check-circle" : "x-circle"}"></i><div><b>${d.passed ? "Connection test passed" : "Connection test failed"}</b> <span class="note">(${d.duration_ms} ms)</span>` +
        d.steps.map((s) => `<div class="${s.ok ? "step-ok" : "step-bad"}"><i class="bi bi-${s.ok ? "check2" : "x"}"></i> ${App.esc(s.step)}${s.detail ? ` <span class="note">– ${App.esc(s.detail)}</span>` : ""}</div>`).join("") + "</div></div>";
    } catch (e) { out.innerHTML = App.errorHtml(e); } finally { btn.disabled = false; }
  },
};
