// Audit log page: filters, pagination, CSV export, retention and purge.
(function () {
  const PAGE_SIZE = 100;
  const view = { offset: 0, total: 0, active: false, facets: null, pendingRefresh: null };
  const el = (id) => document.getElementById(id);
  const RESULT_CLASS = { ok: "ok", failed: "off", denied: "warn" };

  function filters() {
    const params = new URLSearchParams();
    const pairs = {
      username: el("auditUser").value,
      action: el("auditAction").value,
      result: el("auditResult").value,
      since: el("auditSince").value,
      until: el("auditUntil").value,
      text: el("auditText").value.trim(),
    };
    Object.entries(pairs).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
    return params;
  }

  function fillSelect(select, entries, allLabel) {
    const current = select.value;
    select.replaceChildren(new Option(allLabel, ""));
    entries.forEach(([value, label]) => select.add(new Option(label, value)));
    select.value = [...select.options].some((option) => option.value === current) ? current : "";
  }

  function renderFacets(facets) {
    view.facets = facets;
    fillSelect(el("auditUser"), (facets.users || []).map((user) => [user, user]), "All users");
    const actions = Object.entries(facets.actions || {});
    // Group prefixes ("camera.", "ptz.") let one choice match a family of actions.
    const groups = [...new Set(actions.map(([action]) => action.split(".")[0]))]
      .map((prefix) => [`${prefix}.`, `${prefix}.* (all)`]);
    fillSelect(
      el("auditAction"),
      [...groups, ...actions.map(([action, label]) => [action, label])].sort((a, b) => a[0].localeCompare(b[0])),
      "All actions",
    );
    el("auditRetentionDays").value = facets.retention_days || 365;
    const oldest = facets.oldest ? formatTime(facets.oldest) : "—";
    el("auditStorage").textContent =
      `${facets.count} entries, ${formatBytes(facets.size_bytes || 0)} · oldest ${oldest} · kept ${facets.retention_days} days`;
  }

  function describeDetails(entry) {
    const details = entry.details || {};
    return Object.entries(details)
      .map(([key, value]) => `${key.replaceAll("_", " ")}: ${typeof value === "object" ? JSON.stringify(value) : value}`)
      .join(" · ");
  }

  function cell(text, className) {
    const td = document.createElement("td");
    if (className) td.className = className;
    td.textContent = text;
    return td;
  }

  function auditRow(entry) {
    const row = document.createElement("tr");
    const time = cell(formatTime(entry.created_at), "audit-time");
    time.title = entry.created_at;
    const user = cell(entry.username || "—");
    if (entry.role) {
      const role = document.createElement("small");
      role.textContent = ` ${entry.role}`;
      role.className = "muted";
      user.appendChild(role);
    }
    const action = cell(entry.description || entry.action);
    action.title = entry.action;
    if (entry.count > 1) {
      const count = document.createElement("small");
      count.className = "muted";
      count.textContent = ` ×${entry.count}`;
      action.appendChild(count);
    }
    const target = cell(entry.target_name || entry.target_id || entry.target_type || "—");
    if (entry.target_type === "camera" && entry.target_id && can("view_recordings") &&
      /^(recording|ptz|live)\./.test(entry.action)) {
      target.replaceChildren();
      const link = document.createElement("a");
      const at = String(entry.details?.at || "");
      link.href = at ? `#recordings?${new URLSearchParams({ camera: entry.target_id, at })}` : `#recordings?${new URLSearchParams({ camera: entry.target_id })}`;
      link.textContent = entry.target_name || entry.target_id;
      target.appendChild(link);
    }
    const resultCell = document.createElement("td");
    const chip = document.createElement("span");
    chip.className = `chip ${RESULT_CLASS[entry.result] || "warn"}`;
    chip.textContent = entry.result || "ok";
    resultCell.appendChild(chip);
    const source = cell([entry.ip, entry.via].filter(Boolean).join(" · ") || "—", "audit-source");
    source.title = entry.user_agent || "";
    const details = cell(describeDetails(entry), "audit-details");
    row.append(time, user, action, target, resultCell, source, details);
    return row;
  }

  async function load() {
    const params = filters();
    el("auditExport").href = `/api/audit/export.csv${params.toString() ? `?${params}` : ""}`;
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(view.offset));
    const body = el("auditRows");
    try {
      const data = await api(`/api/audit?${params}`);
      view.total = data.total || 0;
      renderFacets(data.facets || {});
      body.replaceChildren(...data.entries.map(auditRow));
      if (!data.entries.length) {
        const row = document.createElement("tr");
        const empty = cell("No entries match these filters.", "empty");
        empty.colSpan = 7;
        row.appendChild(empty);
        body.appendChild(row);
      }
      const first = view.total ? view.offset + 1 : 0;
      const last = Math.min(view.offset + PAGE_SIZE, view.total);
      el("auditCount").textContent = `${view.total} entr${view.total === 1 ? "y" : "ies"}`;
      el("auditPage").textContent = view.total ? `${first}–${last} of ${view.total}` : "";
      el("auditPrev").disabled = view.offset === 0;
      el("auditNext").disabled = view.offset + PAGE_SIZE >= view.total;
    } catch (error) {
      const row = document.createElement("tr");
      const failure = cell(error.message, "empty");
      failure.colSpan = 7;
      row.appendChild(failure);
      body.replaceChildren(row);
    }
  }

  async function saveRetention(event) {
    event.preventDefault();
    el("auditMaintenanceState").textContent = "Saving…";
    try {
      const result = await api("/api/audit/settings", {
        method: "PUT",
        body: JSON.stringify({ retention_days: Number(el("auditRetentionDays").value) }),
      });
      el("auditMaintenanceState").textContent = `Keeping ${result.retention_days} days`;
      load();
    } catch (error) {
      el("auditMaintenanceState").textContent = error.message;
    }
  }

  async function purge(event) {
    event.preventDefault();
    const before = el("auditPurgeBefore").value;
    const question = before
      ? `Delete every audit entry before ${before}? This cannot be undone.`
      : "Delete EVERY audit entry? This cannot be undone.";
    if (!window.confirm(question)) return;
    el("auditMaintenanceState").textContent = "Purging…";
    try {
      const result = await api("/api/audit/purge", {
        method: "POST",
        body: JSON.stringify(before ? { before } : {}),
      });
      el("auditMaintenanceState").textContent = `${result.deleted} entr${result.deleted === 1 ? "y" : "ies"} deleted`;
      view.offset = 0;
      load();
    } catch (error) {
      el("auditMaintenanceState").textContent = error.message;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    el("auditFilter").addEventListener("submit", (event) => {
      event.preventDefault();
      view.offset = 0;
      load();
    });
    el("auditReset").addEventListener("click", () => {
      el("auditFilter").reset();
      view.offset = 0;
      load();
    });
    el("auditPrev").addEventListener("click", () => {
      view.offset = Math.max(0, view.offset - PAGE_SIZE);
      load();
    });
    el("auditNext").addEventListener("click", () => {
      view.offset += PAGE_SIZE;
      load();
    });
    el("auditRetentionForm").addEventListener("submit", saveRetention);
    el("auditPurgeForm").addEventListener("submit", purge);
  });

  document.addEventListener("harpia:navigate", (event) => {
    view.active = event.detail.page === "audit";
    if (!view.active) return;
    const query = event.detail.query;
    if (query?.get("user")) {
      el("auditFilter").reset();
      view.pendingUser = query.get("user");
      el("auditUser").add(new Option(view.pendingUser, view.pendingUser));
      el("auditUser").value = view.pendingUser;
    }
    view.offset = 0;
    load();
  });

  // New entries arrive over SSE; refresh the first page without disrupting paging.
  document.addEventListener("harpia:audit", () => {
    if (!view.active || view.offset > 0) return;
    clearTimeout(view.pendingRefresh);
    view.pendingRefresh = setTimeout(load, 1500);
  });
})();
