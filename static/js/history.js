App.pages.history = {
  q: { q: "", status: "", page: 1, per_page: 15 }, items: [], current: null,
  init() {
    App.$("hs-q").addEventListener("input", App.debounce(() => { this.q.q = App.$("hs-q").value.trim(); this.q.page = 1; this.load(); }));
    App.$("hs-status").addEventListener("change", () => { this.q.status = App.$("hs-status").value; this.q.page = 1; this.load(); });
    App.$("hs-prev").addEventListener("click", () => { this.q.page--; this.load(); });
    App.$("hs-next").addEventListener("click", () => { this.q.page++; this.load(); });
    App.$("hs-clear").addEventListener("click", () => this.clear());
    App.$("hs-body").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-act]"); if (!b) return;
      const item = this.items.find((x) => x.id === +b.dataset.id);
      ({ view: () => this.view(item), rerun: () => this.rerun(item.id), del: () => this.del(item.id) })[b.dataset.act]();
    });
    App.$("hs-m-run").addEventListener("click", () => { bootstrap.Modal.getInstance(App.$("hs-modal")).hide(); this.rerun(this.current.id); });
    App.$("hs-m-copy").addEventListener("click", () => navigator.clipboard.writeText(this.current.sql_text).then(() => App.toast("SQL copied")));
  },
  show() { this.load(); },
  async load() {
    const body = App.$("hs-body"); body.innerHTML = `<tr><td colspan="6">${App.spinner()}</td></tr>`;
    try {
      const d = await App.get("/api/query/history?" + new URLSearchParams(Object.entries(this.q).filter(([, v]) => v !== "")));
      this.items = d.items;
      App.$("hs-total").textContent = App.num(d.summary.total); App.$("hs-ok").textContent = App.num(d.summary.success); App.$("hs-bad").textContent = App.num(d.summary.failed);
      body.innerHTML = d.items.length ? d.items.map((r) => `<tr><td>${App.pill(r.status === "success" ? "Success" : "Failed", r.status === "success" ? "ok" : "fail")}</td>
        <td class="sql-cell" title="${App.esc(r.sql_text)}">${App.esc(r.sql_text.replace(/\s+/g, " ").slice(0, 110))}${r.error_message ? `<div class="note" style="font-family:Inter">${App.esc(r.error_message)}</div>` : ""}</td>
        <td>${App.esc(App.localTime(r.executed_at))}</td><td class="num">${r.duration_ms === null ? "–" : App.ms(r.duration_ms)}</td><td class="num">${r.row_count === null ? "–" : App.num(r.row_count)}</td>
        <td class="text-nowrap"><button class="btn btn-ghost btn-sm" data-act="view" data-id="${r.id}" title="View"><i class="bi bi-eye me-0"></i></button>
        <button class="btn btn-ghost btn-sm" data-act="rerun" data-id="${r.id}" title="Re-run"><i class="bi bi-arrow-repeat me-0"></i></button>
        <button class="btn btn-ghost btn-sm" data-act="del" data-id="${r.id}" title="Delete"><i class="bi bi-trash me-0"></i></button></td></tr>`).join("")
        : `<tr><td colspan="6">${App.empty("clock-history", this.q.q || this.q.status ? "No history entries match your search." : "No queries yet. Run one in the SQL editor and it will appear here.")}</td></tr>`;
      App.$("hs-info").textContent = `${App.num(d.total)} entr${d.total === 1 ? "y" : "ies"}`; App.$("hs-page").textContent = `Page ${d.page} / ${d.pages}`;
      App.$("hs-prev").disabled = d.page <= 1; App.$("hs-next").disabled = d.page >= d.pages;
    } catch (e) { body.innerHTML = `<tr><td colspan="6">${App.errorHtml(e)}</td></tr>`; }
  },
  view(item) {
    this.current = item; App.$("hs-m-sql").textContent = item.sql_text;
    App.$("hs-m-meta").innerHTML = `<dl class="kv"><dt>Status</dt><dd>${App.esc(item.status)}</dd><dt>Executed</dt><dd>${App.esc(App.localTime(item.executed_at))}</dd>
      <dt>Duration</dt><dd>${item.duration_ms === null ? "–" : App.ms(item.duration_ms)}</dd><dt>Records</dt><dd>${item.row_count ?? "–"}</dd><dt>Provider</dt><dd>${App.esc(item.provider_scope)}</dd>
      <dt>Query type</dt><dd>${App.esc(item.query_type || "–")}</dd>${item.error_message ? `<dt>Error</dt><dd class="text-danger">${App.esc(item.error_message)}</dd>` : ""}</dl>`;
    bootstrap.Modal.getOrCreateInstance(App.$("hs-modal")).show();
  },
  async rerun(id) {
    try {
      const d = await App.post("/api/query/history/reexecute", { id });
      App.state.pending = { sql: d.sql, provider: d.provider_scope, result: d }; App.go("query");
    } catch (e) { App.toast(e.message, "err"); this.load(); }
  },
  async del(id) { try { await App.api("DELETE", "/api/query/history/" + id); this.load(); } catch (e) { App.toast(e.message, "err"); } },
  async clear() {
    if (!(await App.confirm("Clear query history?", "All saved queries will be permanently deleted. This cannot be undone.", "Clear history"))) return;
    try { const d = await App.api("DELETE", "/api/query/history", { confirm: true }); App.toast(`Deleted ${d.deleted} entries`); this.load(); } catch (e) { App.toast(e.message, "err"); }
  },
};
