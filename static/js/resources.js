App.pages.resources = {
  q: { q: "", provider: "", resource_type: "", status: "", sort: "resource_name", order: "asc", page: 1, per_page: 25 }, facetsLoaded: false,
  cols: [["resource_name", "Resource name"], ["resource_id", "Resource ID"], ["provider", "Provider"], ["resource_type", "Type"], ["region", "Region"],
         ["status", "Status"], ["cpu_usage", "CPU %", 1], ["memory_gb", "Memory GB", 1], ["storage_gb", "Storage GB", 1]],
  init() {
    const reload = () => { this.q.page = 1; this.load(); };
    App.$("rx-q").addEventListener("input", App.debounce(() => { this.q.q = App.$("rx-q").value; reload(); }));
    [["rx-provider", "provider"], ["rx-type", "resource_type"], ["rx-status", "status"]].forEach(([id, k]) => App.$(id).addEventListener("change", () => { this.q[k] = App.$(id).value; reload(); }));
    App.$("rx-per").addEventListener("change", () => { this.q.per_page = +App.$("rx-per").value; reload(); });
    App.$("rx-reset").addEventListener("click", () => { Object.assign(this.q, { q: "", provider: "", resource_type: "", status: "", page: 1 }); ["rx-q", "rx-provider", "rx-type", "rx-status"].forEach((i) => (App.$(i).value = "")); this.load(); });
    App.$("rx-prev").addEventListener("click", () => { this.q.page--; this.load(); });
    App.$("rx-next").addEventListener("click", () => { this.q.page++; this.load(); });
    App.$("rx-head").addEventListener("click", (ev) => {
      const th = ev.target.closest("th[data-sort]"); if (!th) return;
      const k = th.dataset.sort; this.q.order = this.q.sort === k && this.q.order === "asc" ? "desc" : "asc"; this.q.sort = k; this.q.page = 1; this.load();
    });
  },
  show() { this.load(); },
  fillFacets(f) {
    if (this.facetsLoaded) return; this.facetsLoaded = true;
    const fill = (id, list, label) => { App.$(id).innerHTML = `<option value="">${label}</option>` + list.map((v) => `<option>${App.esc(v)}</option>`).join(""); };
    fill("rx-provider", f.providers, "All providers"); fill("rx-type", f.resource_types, "All types"); fill("rx-status", f.statuses, "All statuses");
  },
  async load() {
    const body = App.$("rx-body"); body.innerHTML = `<tr><td colspan="9">${App.spinner()}</td></tr>`;
    const params = new URLSearchParams(Object.entries(this.q).filter(([, v]) => v !== "" && v !== null));
    try {
      const d = await App.get("/api/resources?" + params);
      this.fillFacets(d.facets);
      App.$("rx-head").innerHTML = "<tr>" + this.cols.map(([k, label, num]) => {
        const arrow = d.sort === k ? (d.order === "asc" ? " ▲" : " ▼") : "";
        return `<th class="sortable ${num ? "num" : ""}" data-sort="${k}" aria-sort="${d.sort === k ? (d.order === "asc" ? "ascending" : "descending") : "none"}">${label}${arrow}</th>`;
      }).join("") + "</tr>";
      if (!d.items.length) { body.innerHTML = `<tr><td colspan="9">${App.empty("search", "No resources match these filters.")}</td></tr>`; }
      else body.innerHTML = d.items.map((r) => `<tr><td><b>${App.esc(r.resource_name)}</b></td><td class="mono" style="font-size:12px">${App.esc(r.resource_id)}</td><td>${App.providerPill(r.provider)}</td>` +
        `<td>${App.esc(r.resource_type)}</td><td>${App.esc(r.region)}</td><td>${App.statusPill(r.status)}</td>` +
        `<td class="num" ${r.cpu_usage > 70 ? 'style="color:var(--bad);font-weight:600"' : ""}>${r.cpu_usage === null ? App.cell(null) : r.cpu_usage.toFixed(1)}</td>` +
        `<td class="num">${r.memory_gb === null ? App.cell(null) : r.memory_gb}</td><td class="num">${r.storage_gb === null ? App.cell(null) : Number(r.storage_gb).toLocaleString()}</td></tr>`).join("");
      const from = d.total ? (d.page - 1) * d.per_page + 1 : 0, to = Math.min(d.page * d.per_page, d.total);
      App.$("rx-info").textContent = `Showing ${from}–${to} of ${App.num(d.total)} resources`;
      App.$("rx-page").textContent = `Page ${d.page} / ${d.pages}`;
      App.$("rx-prev").disabled = d.page <= 1; App.$("rx-next").disabled = d.page >= d.pages;
    } catch (e) { body.innerHTML = `<tr><td colspan="9">${App.errorHtml(e)}</td></tr>`; }
  },
};
