// Events page: filterable, paginated feed with links into the recordings player.
(function () {
  const PAGE_SIZE = 50;
  const view = { offset: 0, total: 0, loaded: false, active: false };
  const el = (id) => document.getElementById(id);

  function filters() {
    const params = new URLSearchParams();
    const pairs = {
      camera_id: el("eventsCamera").value,
      level: el("eventsLevel").value,
      kind: el("eventsKind").value,
      since: el("eventsSince").value,
      until: el("eventsUntil").value,
    };
    Object.entries(pairs).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
    return params;
  }

  function renderCameraFilter() {
    const select = el("eventsCamera");
    const current = select.value;
    select.replaceChildren(new Option("All cameras", ""));
    (state.cameras || []).forEach((camera) => select.add(new Option(camera.name, camera.id)));
    select.value = [...select.options].some((option) => option.value === current) ? current : "";
  }

  function levelClass(level) {
    return level === "error" ? "off" : level === "warn" ? "warn" : "ok";
  }

  function eventRow(event) {
    const row = document.createElement("div");
    row.className = `event event-${event.kind || "recorder"}`;
    const time = document.createElement("time");
    time.textContent = formatTime(event.created_at);
    const level = document.createElement("span");
    level.className = `chip ${levelClass(event.level)}`;
    level.textContent = event.kind === "detection" ? "detection" : event.level;
    const camera = document.createElement("strong");
    camera.className = "event-camera";
    camera.textContent = event.camera_name || event.camera_id || "";
    const message = document.createElement("span");
    message.className = "event-message";
    message.textContent = event.message;
    row.append(time, level, camera, message);
    if (event.local_time && can("view_recordings")) {
      const link = document.createElement("a");
      link.className = "event-open";
      const params = new URLSearchParams({ camera: event.camera_id, at: event.local_time });
      link.href = `#recordings?${params}`;
      link.textContent = "Play ▶";
      link.title = "Open the recording at this moment";
      row.appendChild(link);
    }
    return row;
  }

  async function load() {
    const target = el("events");
    const params = filters();
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(view.offset));
    try {
      const data = await api(`/api/events?${params}`);
      view.total = data.total || 0;
      view.loaded = true;
      target.replaceChildren();
      if (!data.events.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No events match these filters.";
        target.appendChild(empty);
      }
      data.events.forEach((event) => target.appendChild(eventRow(event)));
      const first = view.total ? view.offset + 1 : 0;
      const last = Math.min(view.offset + PAGE_SIZE, view.total);
      el("eventsCount").textContent = `${view.total} event(s)`;
      el("eventsPage").textContent = view.total ? `${first}–${last} of ${view.total}` : "";
      el("eventsPrev").disabled = view.offset === 0;
      el("eventsNext").disabled = view.offset + PAGE_SIZE >= view.total;
    } catch (error) {
      target.replaceChildren();
      const failure = document.createElement("div");
      failure.className = "empty";
      failure.textContent = error.message;
      target.appendChild(failure);
    }
  }

  function matchesFilters(event) {
    const params = filters();
    if (params.has("until") || view.offset > 0) return false;
    if (params.get("camera_id") && params.get("camera_id") !== event.camera_id) return false;
    if (params.get("level") && params.get("level") !== event.level) return false;
    if (params.get("kind") && params.get("kind") !== (event.kind || "recorder")) return false;
    return true;
  }

  document.addEventListener("DOMContentLoaded", () => {
    el("eventsFilter").addEventListener("submit", (event) => {
      event.preventDefault();
      view.offset = 0;
      load();
    });
    el("eventsReset").addEventListener("click", () => {
      el("eventsFilter").reset();
      view.offset = 0;
      load();
    });
    el("eventsPrev").addEventListener("click", () => {
      view.offset = Math.max(0, view.offset - PAGE_SIZE);
      load();
    });
    el("eventsNext").addEventListener("click", () => {
      view.offset += PAGE_SIZE;
      load();
    });
  });

  document.addEventListener("harpia:navigate", (event) => {
    view.active = event.detail.page === "events";
    if (!view.active) return;
    renderCameraFilter();
    const camera = event.detail.query?.get("camera");
    if (camera) el("eventsCamera").value = camera;
    load();
  });

  document.addEventListener("harpia:status", () => {
    if (view.active) renderCameraFilter();
  });

  document.addEventListener("harpia:camera-event", (event) => {
    if (!view.active || !view.loaded || !matchesFilters(event.detail)) return;
    load();
  });

  document.addEventListener("harpia:realtime", (event) => {
    el("eventsLive").hidden = !event.detail.connected;
  });
})();
