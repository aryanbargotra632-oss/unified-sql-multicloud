App.pages.benchmark = {
  presets: [], palette: [App.colors.violet, App.colors.aqua, "#f2a600"],
  init() {
    App.$("bm-run").addEventListener("click", () => this.run());
    App.$("bm-preset").addEventListener("change", () => {
      const p = this.presets.find((x) => x.id === App.$("bm-preset").value); if (!p) return;
      App.$("bm-a").value = p.queries[0].sql; App.$("bm-b").value = p.queries[1] ? p.queries[1].sql : ""; App.$("bm-provider").value = p.provider;
      this.labels = p.queries.map((q) => q.label);
    });
    App.get("/api/benchmark/presets").then((d) => { this.presets = d.presets; App.$("bm-preset").innerHTML += d.presets.map((p) => `<option value="${p.id}">${App.esc(p.title)}</option>`).join(""); }).catch(() => {});
  },
  show() {},
  async run() {
    const qs = [{ label: (this.labels && this.labels[0]) || "Query A", sql: App.$("bm-a").value }];
    if (App.$("bm-b").value.trim()) qs.push({ label: (this.labels && this.labels[1]) || "Query B", sql: App.$("bm-b").value });
    const btn = App.$("bm-run"); btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Running…';
    App.$("bm-error").innerHTML = "";
    try {
      const d = await App.post("/api/benchmark/run", { queries: qs, provider: App.$("bm-provider").value, runs: +App.$("bm-runs").value, dialect: App.prefs.get().dialect });
      this.render(d);
    } catch (e) { App.showError(App.$("bm-error"), e); App.$("bm-out").classList.add("d-none"); }
    finally { btn.disabled = false; btn.innerHTML = '<i class="bi bi-speedometer2"></i>Run benchmark'; }
  },
  render(d) {
    App.$("bm-out").classList.remove("d-none");
    const res = d.results, ok = res.filter((r) => r.stats);
    App.$("bm-meta").textContent = `${d.label} · ${d.environment.engine} · ${d.environment.attach_mode} mode`;
    App.$("bm-body").innerHTML = res.map((r, i) => {
      const s = r.stats;
      return `<tr><td><span class="sw" style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${this.palette[i]};margin-right:6px"></span><b>${App.esc(r.label)}</b></td><td>${App.esc(r.query_type || "–")}</td>
        <td>${r.status === "success" ? App.pill("Success", "ok") : `<span title="${App.esc(r.error.message)}">${App.pill("Failed", "fail")}</span> <span class="note">${App.esc(r.error.message)}</span>`}</td>
        <td class="num">${App.num(r.row_count)}</td><td class="num">${s ? s.runs_completed : "–"}</td><td class="num">${s ? s.min_ms : "–"}</td><td class="num"><b>${s ? s.avg_ms : "–"}</b></td>
        <td class="num">${s ? s.median_ms : "–"}</td><td class="num">${s ? s.max_ms : "–"}</td><td class="num">${s ? s.stdev_ms : "–"}</td><td class="num">${s && s.vs_fastest ? (s.vs_fastest === 1 ? "fastest" : s.vs_fastest + "×") : "–"}</td></tr>`;
    }).join("");
    if (!ok.length) { App.$("bm-ch-avg").parentElement.innerHTML = App.empty("exclamation-triangle", "No query completed, so there is nothing to chart."); return; }
    App.makeChart("bm-ch-avg", { type: "bar", data: { labels: ok.map((r) => r.label), datasets: [{ data: ok.map((r) => r.stats.avg_ms), backgroundColor: ok.map((r) => this.palette[res.indexOf(r)]), ...App.barStyle, maxBarThickness: 80 }] },
      options: { scales: { y: { beginAtZero: true, grid: App.gridStyle, border: { display: false }, title: { display: true, text: "ms" } }, x: { grid: { display: false } } },
                 plugins: { tooltip: { callbacks: { label: (i) => ` ${i.parsed.y} ms average` } } } } });
    const n = Math.max(...ok.map((r) => r.durations_ms.length));
    App.makeChart("bm-ch-runs", { type: "line", data: { labels: Array.from({ length: n }, (_, i) => "Run " + (i + 1)),
      datasets: ok.map((r) => ({ label: r.label, data: r.durations_ms, borderColor: this.palette[res.indexOf(r)], backgroundColor: this.palette[res.indexOf(r)], borderWidth: 2, pointRadius: 4, pointBorderColor: "#fff", pointBorderWidth: 2, tension: 0.15 })) },
      options: { interaction: { mode: "index", intersect: false }, scales: { y: { beginAtZero: true, grid: App.gridStyle, border: { display: false }, title: { display: true, text: "ms" } }, x: { grid: { display: false } } },
                 plugins: { tooltip: { callbacks: { label: (i) => ` ${i.dataset.label}: ${i.parsed.y} ms` } } } } });
    App.legend(App.$("bm-legend"), ok.map((r) => ({ label: r.label, color: this.palette[res.indexOf(r)] })));
  },
};
