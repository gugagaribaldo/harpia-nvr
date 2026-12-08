// Live updates from the server over Server-Sent Events (/api/stream).
// Camera events are re-broadcast as `harpia:camera-event` and audit entries as
// `harpia:audit`; camera and status changes trigger a debounced status reload.
(function () {
  const realtime = { connected: false, source: null };
  let reloadTimer = null;
  let retryTimer = null;
  let retryDelay = 3000;

  function scheduleStatusReload() {
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => {
      if (typeof loadStatus === "function") loadStatus().catch(() => {});
    }, 750);
  }

  function setConnected(value) {
    realtime.connected = value;
    document.body.classList.toggle("realtime-connected", value);
    document.dispatchEvent(new CustomEvent("harpia:realtime", { detail: { connected: value } }));
  }

  function parse(message) {
    try {
      return JSON.parse(message.data);
    } catch {
      return null;
    }
  }

  function connect() {
    if (!("EventSource" in window) || realtime.source) return;
    const source = new EventSource("/api/stream", { withCredentials: true });
    realtime.source = source;
    source.addEventListener("open", () => {
      retryDelay = 3000;
      setConnected(true);
    });
    source.addEventListener("camera_event", (message) => {
      const event = parse(message);
      if (!event) return;
      if (typeof state === "object" && Array.isArray(state.events)) {
        state.events.unshift(event);
        state.events.length = Math.min(state.events.length, 50);
        window.harpiaNvrUi?.render?.();
      }
      document.dispatchEvent(new CustomEvent("harpia:camera-event", { detail: event }));
    });
    source.addEventListener("audit", (message) => {
      document.dispatchEvent(new CustomEvent("harpia:audit", { detail: parse(message) || {} }));
    });
    source.addEventListener("cameras_changed", scheduleStatusReload);
    source.addEventListener("status_changed", scheduleStatusReload);
    source.addEventListener("error", () => {
      // The server closes long streams on purpose; EventSource retries on its
      // own unless the connection was refused (e.g. signed out).
      if (source.readyState === EventSource.CLOSED) {
        setConnected(false);
        realtime.source = null;
        clearTimeout(retryTimer);
        retryTimer = setTimeout(connect, retryDelay);
        retryDelay = Math.min(retryDelay * 2, 60000);
      } else {
        setConnected(false);
      }
    });
  }

  function disconnect() {
    realtime.source?.close();
    realtime.source = null;
    setConnected(false);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    if (!realtime.source) connect();
  });
  document.addEventListener("harpia:status", connect, { once: true });

  realtime.connect = connect;
  realtime.disconnect = disconnect;
  window.harpiaRealtime = realtime;
})();
