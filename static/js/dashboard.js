App.pages.overview = {
  init() { App.$("dash-refresh").addEventListener("click", () => this.load(true)); },
  show() { this.load(false); },
  async load(manual) {
    const err = App.$("dash-error"); err.innerHTML = "";
    try {
      const d = await App.get("/api/dashboard/stats");
      document.querySelectorAll("#dash-stats [data-k]").forEach((el) => { el.textContent = App.num(d.totals[el.dataset.k]); });
      this.charts(d.charts);
      App.$("dash-sources").innerHTML = d.sources.map((s) => `<tr><td>${App.esc(s.source_database)}</td><td class="mono">${App.esc(s.source_table)}</td><td class="num">${App.num(s.total)}</td></tr>`).join("");
      App.$("dash-meta").textContent = "Updated " + App.localTime(d.generated_at) + " · " + d.attach_mode + " mode";
      if (manual) App.toast("Statistics refreshed");
    } catch (e) { App.showError(err, e); }
  },
  charts(c) {
    const P = { AWS: App.colors.aws, Azure: App.colors.azure };
    const gap = { borderColor: "#ffffff", borderWidth: 2 };
    // 1 - by provider
    App.makeChart("ch-provider", { type: "bar", data: { labels: c.by_provider.map((r) => r.provider),
      datasets: [{ data: c.by_provider.map((r) => r.total), backgroundColor: c.by_provider.map((r) => P[r.provider]), ...App.barStyle, maxBarThickness: 72 }] },
      options: { scales: { y: { beginAtZero: true, grid: App.gridStyle, border: { display: false }, ticks: { precision: 0 } }, x: { grid: { display: false } } },
                 plugins: { tooltip: { callbacks: { label: (i) => ` ${i.parsed.y} resources` } } } } });
    App.legend(App.$("lg-provider"), c.by_provider.map((r) => ({ label: r.provider, color: P[r.provider], value: r.total })));
    App.tableView(App.$("tv-provider"), ["Provider", "Resources"], c.by_provider.map((r) => [r.provider, r.total]));
    // 2 - by type, grouped by provider
    const types = [...new Set(c.by_type.map((r) => r.resource_type))];
    const provs = ["AWS", "Azure"];
    const val = (t, p) => (c.by_type.find((r) => r.resource_type === t && r.provider === p) || {}).total || 0;
    App.makeChart("ch-type", { type: "bar", data: { labels: types, datasets: provs.map((p) => ({ label: p, data: types.map((t) => val(t, p)), backgroundColor: P[p], ...App.barStyle, maxBarThickness: 40 })) },
      options: { scales: { y: { beginAtZero: true, grid: App.gridStyle, border: { display: false }, ticks: { precision: 0 } }, x: { grid: { display: false } } },
                 plugins: { tooltip: { callbacks: { label: (i) => ` ${i.dataset.label}: ${i.parsed.y}` } } } } });
    App.legend(App.$("lg-type"), provs.map((p) => ({ label: p, color: P[p] })));
    App.tableView(App.$("tv-type"), ["Type", "AWS", "Azure"], types.map((t) => [t, val(t, "AWS"), val(t, "Azure")]));
    // 3 - VM states
    const sc = { running: App.colors.good, stopped: App.colors.serious, pending: App.colors.warning, terminated: App.colors.muted };
    App.makeChart("ch-status", { type: "doughnut", data: { labels: c.vm_status.map((r) => r.status),
      datasets: [{ data: c.vm_status.map((r) => r.total), backgroundColor: c.vm_status.map((r) => sc[r.status] || App.colors.muted), ...gap }] },
      options: { cutout: "62%", plugins: { tooltip: { callbacks: { label: (i) => ` ${i.label}: ${i.parsed}` } } } } });
    App.legend(App.$("lg-status"), c.vm_status.map((r) => ({ label: r.status, color: sc[r.status] || App.colors.muted, value: r.total })));
    App.tableView(App.$("tv-status"), ["VM state", "Count"], c.vm_status.map((r) => [r.status, r.total]));
    // 4 - regions (stacked, horizontal)
    const geos = [...new Set(c.by_region.map((r) => r.geography))];
    const gv = (g, p) => (c.by_region.find((r) => r.geography === g && r.provider === p) || {}).total || 0;
    geos.sort((a, b) => gv(b, "AWS") + gv(b, "Azure") - gv(a, "AWS") - gv(a, "Azure"));
    App.makeChart("ch-region", { type: "bar", data: { labels: geos, datasets: provs.map((p) => ({ label: p, data: geos.map((g) => gv(g, p)), backgroundColor: P[p], borderColor: "#fff", borderWidth: 2, maxBarThickness: 26 })) },
      options: { indexAxis: "y", scales: { x: { stacked: true, beginAtZero: true, grid: App.gridStyle, border: { display: false }, ticks: { precision: 0 } }, y: { stacked: true, grid: { display: false } } },
                 plugins: { tooltip: { callbacks: { label: (i) => ` ${i.dataset.label}: ${i.parsed.x}` } } } } });
    App.legend(App.$("lg-region"), provs.map((p) => ({ label: p, color: P[p] })));
    App.tableView(App.$("tv-region"), ["Region group", "AWS", "Azure"], geos.map((g) => [g, gv(g, "AWS"), gv(g, "Azure")]));
  },
};
