(() => {
  const pageTitles = {
    dashboard: "Dashboard",
    live: "Live View",
    recordings: "Recordings",
    events: "Events",
    cameras: "Cameras",
    audit: "Audit log",
    settings: "Settings",
    account: "My account",
  };

  const wallCameraStorageKey = "harpia-nvr-live-wall-cameras";
  const wallLayoutStorageKey = "harpia-nvr-live-wall-layout";
  const wallRotationKey = "harpia-nvr-live-wall-rotation";
  const wallLayouts = {
    "1x1": { columns: 1, rows: 1, tiles: [{ row: 0, col: 0 }] },
    "2x2": { columns: 2, rows: 2, tiles: [
      { row: 0, col: 0 }, { row: 0, col: 1 },
      { row: 1, col: 0 }, { row: 1, col: 1 },
    ] },
    "3x3": { columns: 3, rows: 3, tiles: Array.from({ length: 9 }, (_, index) => ({
      row: Math.floor(index / 3), col: index % 3,
    })) },
    "4x4": { columns: 4, rows: 4, tiles: Array.from({ length: 16 }, (_, index) => ({
      row: Math.floor(index / 4), col: index % 4,
    })) },
    "1+5": { columns: 3, rows: 3, tiles: [
      { row: 0, col: 0, rowSpan: 2, colSpan: 2 },
      { row: 0, col: 2 }, { row: 1, col: 2 }, { row: 2, col: 2 },
      { row: 2, col: 0 }, { row: 2, col: 1 },
    ] },
    "1+7": { columns: 4, rows: 3, tiles: [
      { row: 0, col: 0, rowSpan: 2, colSpan: 2 },
      { row: 0, col: 2 }, { row: 1, col: 2 }, { row: 2, col: 2 },
      { row: 0, col: 3 }, { row: 1, col: 3 }, { row: 2, col: 3 },
      { row: 2, col: 0, colSpan: 2 },
    ] },
  };
  const legacyLayoutValues = {
    "1": "1x1",
    "2": "2x2",
    "4": "2x2",
    "6": "3x3",
    "9": "3x3",
  };
  let activePage = "dashboard";
  let wallPage = 0;
  let focusedWallCameraId = "";
  let wallRotationTimer = null;
  let wallWatchdogTimer = null;
  const kioskRoute = window.location.pathname === "/wall";
  let kioskMode = kioskRoute;

  function el(id) {
    return document.getElementById(id);
  }

  function safeStorageGet(key) {
    try {
      return localStorage.getItem(key);
    } catch (_error) {
      return null;
    }
  }

  function safeStorageSet(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (_error) {
      // The UI still works without persisted preferences.
    }
  }

  function pageFromLocation(value) {
    return String(value || "").replace(/^#/, "").split("?")[0].trim().toLowerCase();
  }

  function normalizedPage(value) {
    const page = pageFromLocation(value);
    return pageTitles[page] ? page : "dashboard";
  }

  function navigate(page, { updateHash = true } = {}) {
    const requested = String(page || "");
    let next = normalizedPage(requested);
    if (typeof pageAllowed === "function" && !pageAllowed(next)) {
      next = typeof defaultPage === "function" ? defaultPage() : "live";
    }
    activePage = next;
    document.body.classList.toggle("live-wall-active", next === "live");

    document.querySelectorAll("[data-page]").forEach((section) => {
      const active = section.dataset.page === next;
      section.hidden = !active;
      section.classList.toggle("active", active);
    });

    document.querySelectorAll(".nav-item[data-page-target]").forEach((button) => {
      const active = button.dataset.pageTarget === next;
      button.classList.toggle("active", active);
      button.setAttribute("aria-current", active ? "page" : "false");
    });

    const title = el("pageTitle");
    if (title) title.textContent = pageTitles[next];

    const query = requested.includes("?") && normalizedPage(requested) === next
      ? requested.slice(requested.indexOf("?"))
      : "";
    if (updateHash && window.location.hash !== `#${next}${query}`) {
      history.pushState(null, "", `#${next}${query}`);
    }
    document.dispatchEvent(new CustomEvent("harpia:navigate", {
      detail: { page: next, query: new URLSearchParams(query.replace(/^\?/, "")) },
    }));

    if (next === "cameras" && typeof maskRtspUrl === "function") maskRtspUrl();

    if (next === "live") {
      renderLiveWall();
    } else {
      stopWallPlayers();
      if (typeof stopLive === "function" && state.liveActive) {
        stopLive();
      }
    }
  }

  function currentWallLayout() {
    const value = el("wallLayout")?.value || "2x2";
    return wallLayouts[value] ? value : "2x2";
  }

  function wallCapacity() {
    return wallLayouts[currentWallLayout()].tiles.length;
  }

  function storedWallIds() {
    const raw = safeStorageGet(wallCameraStorageKey);
    if (!raw) return null;
    try {
      const value = JSON.parse(raw);
      return Array.isArray(value) ? value.map((id) => (id == null ? "" : String(id))) : null;
    } catch (_error) {
      return null;
    }
  }

  function selectedWallIds() {
    const available = new Set((state.cameras || []).map((camera) => String(camera.id)));
    const stored = storedWallIds();
    const ids = stored !== null
      ? stored.filter((id) => available.has(id))
      : (state.cameras || [])
        .filter((camera) => camera.enabled)
        .map((camera) => String(camera.id));
    return [...new Set(ids)];
  }

  function selectedWallSlots() {
    const ids = selectedWallIds();
    const capacity = wallCapacity();
    const pageIds = wallPageSlice(ids, wallPage, capacity);
    return [...pageIds, ...Array(Math.max(0, capacity - pageIds.length)).fill("")];
  }

  function wallPageSlice(ids, page, capacity) {
    const pageCount = Math.max(1, Math.ceil(ids.length / capacity));
    wallPage = ((page % pageCount) + pageCount) % pageCount;
    return ids.slice(wallPage * capacity, (wallPage + 1) * capacity);
  }

  function wallPageCount() {
    return Math.max(1, Math.ceil(selectedWallIds().length / wallCapacity()));
  }

  function saveWallSlots(slots) {
    safeStorageSet(wallCameraStorageKey, JSON.stringify(slots));
  }

  function cameraState(camera) {
    const recorder = state.recorders?.[camera.id];
    const relay = state.relays?.[camera.id];

    if (!camera.enabled) {
      return { label: "disabled", className: "off", issue: true };
    }
    if (relay?.available !== true || relay?.media_state === "stalled") {
      return { label: "recovering", className: "warn", issue: true };
    }
    if (recorder?.paused) {
      return { label: "paused", className: "warn", issue: false };
    }
    if (recorder?.running) {
      return { label: "recording", className: "ok", issue: false };
    }
    return { label: "live", className: "ok", issue: false };
  }

  function renderDashboard() {
    const cameras = state.cameras || [];
    const recording = cameras.filter((camera) => state.recorders?.[camera.id]?.running).length;
    const attention = cameras.filter((camera) => cameraState(camera).issue).length;

    if (el("dashboardCameraCount")) {
      el("dashboardCameraCount").textContent = String(cameras.length);
      el("dashboardCameraDetail").textContent =
        cameras.length === 1 ? "1 camera configured" : `${cameras.length} cameras configured`;
    }

    if (el("dashboardRecordingCount")) {
      el("dashboardRecordingCount").textContent = String(recording);
      el("dashboardRecordingDetail").textContent =
        recording === 1 ? "1 recorder active" : `${recording} recorders active`;
    }

    if (el("dashboardStorage")) {
      const disk = state.disk || {};
      el("dashboardStorage").textContent =
        Number.isFinite(disk.free) ? formatBytes(disk.free) : "—";
      el("dashboardStorageDetail").textContent =
        Number.isFinite(disk.total)
          ? `${formatBytes(disk.used)} used of ${formatBytes(disk.total)}`
          : "Storage unavailable";
    }

    if (el("dashboardHealth")) {
      el("dashboardHealth").textContent = String(attention);
      el("dashboardHealthDetail").textContent =
        attention === 0
          ? "Everything looks good"
          : attention === 1
            ? "1 camera needs attention"
            : `${attention} cameras need attention`;
    }

    const grid = el("dashboardCameraGrid");
    if (grid) {
      grid.innerHTML = "";
      if (!cameras.length) {
        grid.innerHTML = '<div class="empty">No cameras configured yet.</div>';
      } else {
        cameras.forEach((camera) => {
          const status = cameraState(camera);
          const card = document.createElement("article");
          card.className = "dashboard-camera-card";
          card.innerHTML = `
            <header>
              <strong>${escapeHtml(camera.name)}</strong>
              <span class="chip ${status.className}">${status.label}</span>
            </header>
            <div class="camera-card-meta">
              <span class="chip">${camera.segment_seconds}s segments</span>
              <span class="chip">${camera.retention_days}d retention</span>
              ${camera.ptz_enabled ? '<span class="chip ok">PTZ</span>' : ""}
            </div>
            <div>
              <button type="button" data-dashboard-live>Live</button>
              <button type="button" data-dashboard-settings>Settings</button>
            </div>
          `;
          card.querySelector("[data-dashboard-live]").addEventListener("click", () => {
            navigate("live");
            const select = el("liveCamera");
            if (select) {
              select.value = camera.id;
              state.liveCameraId = camera.id;
              select.dispatchEvent(new Event("change"));
              if (!state.liveActive) startLive();
            }
          });
          card.querySelector("[data-dashboard-settings]").addEventListener("click", () => {
            editCamera(camera);
            navigate("cameras");
          });
          grid.appendChild(card);
        });
      }
    }

    const events = el("dashboardEvents");
    if (events) {
      const recent = (state.events || []).slice(0, 8);
      events.innerHTML = "";
      if (!recent.length) {
        events.innerHTML = '<div class="empty">No recent events.</div>';
      } else {
        recent.forEach((event) => {
          const item = document.createElement("article");
          item.className = "dashboard-event";
          const levelClass =
            event.level === "error" ? "off" : event.level === "warn" ? "warn" : "ok";
          item.innerHTML = `
            <div>
              <span class="chip ${levelClass}">${escapeHtml(event.level)}</span>
              <time>${formatTime(event.created_at)}</time>
            </div>
            <p>${escapeHtml(event.message)}</p>
          `;
          events.appendChild(item);
        });
      }
    }
  }

  function renderWallCameraPicker() {
    const target = el("wallCameraPicker");
    if (!target) return;

    const slots = selectedWallIds();
    const minimumSlots = Math.max(slots.length, (state.cameras || []).length);
    target.innerHTML = "";

    if (!(state.cameras || []).length) {
      target.innerHTML = '<div class="empty">No cameras configured.</div>';
      return;
    }

    Array.from({ length: minimumSlots }, (_, index) => slots[index] || "").forEach((cameraId, index) => {
      const row = document.createElement("label");
      row.className = "camera-picker-position";
      const title = document.createElement("span");
      title.textContent = `Position ${index + 1}`;
      const select = document.createElement("select");
      select.setAttribute("aria-label", `Camera for position ${index + 1}`);
      select.innerHTML = '<option value="">Empty</option>';
      (state.cameras || []).forEach((camera) => {
        const option = document.createElement("option");
        option.value = String(camera.id);
        option.textContent = camera.name;
        option.selected = String(camera.id) === cameraId;
        select.appendChild(option);
      });
      select.addEventListener("change", () => {
        const next = Array.from(
          { length: minimumSlots },
          (_, slotIndex) => slots[slotIndex] || "",
        );
        const chosen = select.value;
        if (chosen) {
          next.forEach((id, slotIndex) => {
            if (slotIndex !== index && id === chosen) next[slotIndex] = "";
          });
        }
        next[index] = chosen;
        saveWallSlots(next.filter(Boolean));
        renderWallCameraPicker();
        renderLiveWall();
      });
      row.append(title, select);
      target.appendChild(row);
    });
  }

  function emptyWallTile(index) {
    const tile = document.createElement("article");
    tile.className = "wall-tile wall-tile-unassigned";
    tile.dataset.wallSlot = String(index);
    tile.innerHTML = `<div class="wall-slot-empty">Choose a camera for position ${index + 1}</div>`;
    return tile;
  }

  function wallTile(camera) {
    const tile = document.createElement("article");
    tile.className = "wall-tile";
    tile.dataset.cameraId = camera.id;
    tile.innerHTML = `
      <harpia-nvr-live-player hidden></harpia-nvr-live-player>
      <div class="wall-tile-empty">Connecting…</div>
      <div class="wall-tile-header">
        <strong>${escapeHtml(camera.name)}</strong>
        <span class="wall-tile-state">connecting</span>
      </div>
      ${wallPtzControls(camera)}
      <div class="wall-tile-actions">
        <button type="button" data-focus>Expand</button>
      </div>
    `;

    // Click a camera to focus it; click the focused camera to return to the wall.
    tile.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      if (focusedWallCameraId) exitWallFocus();
      else focusWallCamera(camera.id);
    });
    tile.querySelector("[data-focus]").addEventListener("click", (event) => {
      event.stopPropagation();
      if (focusedWallCameraId) {
        exitWallFocus();
      } else {
        focusWallCamera(camera.id);
      }
    });

    function focusWallCamera(cameraId) {
      focusedWallCameraId = String(cameraId);
      const select = el("liveCamera");
      if (!select) return;
      select.value = cameraId;
      state.liveCameraId = cameraId;
      select.dispatchEvent(new Event("change"));
      renderLiveWall();
    }

    const player = tile.querySelector("harpia-nvr-live-player");
    bindWallPtzControls(tile, camera);
    player.addEventListener("harpia-nvr-stream-state", (event) => {
      const label = tile.querySelector(".wall-tile-state");
      const empty = tile.querySelector(".wall-tile-empty");
      const streamState = event.detail?.state;
      const detail = event.detail?.detail;

      if (streamState === "playing") {
        label.textContent = String(detail || "live").toUpperCase();
        empty.hidden = true;
      } else if (streamState === "mode") {
        label.textContent = String(detail || "live").toUpperCase();
      } else if (streamState === "warning") {
        label.textContent = "warning";
        empty.hidden = false;
        empty.textContent = String(detail || "Stream warning");
      } else if (streamState === "reconnecting") {
        label.textContent = "reconnecting";
        empty.hidden = false;
        empty.textContent = "Reconnecting…";
      } else if (streamState === "connecting") {
        label.textContent = "connecting";
      }
    });

    return tile;
  }

  function cameraHasPtzFeature(camera, feature) {
    if (!camera?.ptz_enabled || camera.ptz_type === "none") return false;
    const features = Array.isArray(camera.ptz_features)
      ? camera.ptz_features
      : [];
    return features.includes(feature)
      || (features.length === 0 && (feature === "pt" || feature === "home"));
  }

  function wallPtzControls(camera) {
    if (!cameraHasPtzFeature(camera, "pt")) return "";
    const home = cameraHasPtzFeature(camera, "home")
      ? '<button type="button" data-wall-ptz="home" title="Go to home position" aria-label="Go to home position">⌂</button>'
      : wallMainPreset(camera)
        ? '<button type="button" data-wall-ptz="preset" title="Go to main position" aria-label="Go to main position">⌂</button>'
        : "";
    const saveHome = camera.ptz_type === "onvif"
      ? '<button type="button" data-wall-ptz="set_home" title="Save current position as home" aria-label="Save current position as home">★</button>'
      : "";
    return `
      <div class="wall-ptz">
        <button type="button" data-wall-ptz="up" title="Move up" aria-label="Move up">▲</button>
        <button type="button" data-wall-ptz="left" title="Move left" aria-label="Move left">◀</button>
        <span class="wall-ptz-center"></span>
        <button type="button" data-wall-ptz="right" title="Move right" aria-label="Move right">▶</button>
        <button type="button" data-wall-ptz="down" title="Move down" aria-label="Move down">▼</button>
        <div class="wall-ptz-actions">${home}${saveHome}</div>
      </div>
    `;
  }

  function bindWallPtzControls(tile, camera) {
    const controls = tile.querySelector(".wall-ptz");
    if (!controls) return;
    controls.addEventListener("click", (event) => event.stopPropagation());
    controls.querySelectorAll("[data-wall-ptz]").forEach((button) => {
      const action = button.dataset.wallPtz;
      if (["up", "down", "left", "right"].includes(action)
          && camera.ptz_type === "onvif") {
        button.addEventListener("pointerdown", (event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          button.setPointerCapture?.(event.pointerId);
          button.dataset.holding = "true";
          sendWallPtz(camera, action, true);
        });
        const stop = () => {
          if (button.dataset.holding !== "true") return;
          button.dataset.holding = "";
          sendWallPtz(camera, "stop");
        };
        button.addEventListener("pointerup", stop);
        button.addEventListener("pointercancel", stop);
        button.addEventListener("lostpointercapture", stop);
        return;
      }
      button.addEventListener("click", () => {
        sendWallPtz(
          camera,
          action,
          false,
          action === "preset"
            ? wallMainPreset(camera)?.token
            : "",
        );
      });
    });
  }

  function wallMainPreset(camera) {
    return (camera.ptz_presets || []).find(
      (preset) => String(preset.name || "").trim().toLowerCase() === "main",
    );
  }

  async function sendWallPtz(camera, action, continuous = false, presetToken = "") {
    try {
      const result = await api(`/api/cameras/${camera.id}/ptz`, {
        method: "POST",
        body: JSON.stringify({
          action,
          speed: camera.ptz_speed || 0.55,
          duration_ms: ["home", "set_home", "stop"].includes(action) ? 0 : 300,
          continuous,
          ...(presetToken ? { preset_token: presetToken } : {}),
        }),
      });
      showWallPtzStatus(
        camera,
        action === "set_home"
          ? "Main position saved"
          : action === "preset" || action === "home"
            ? "Main position restored"
            : "Moving",
      );
      if (action === "set_home" && result.ok) {
        camera.ptz_features = [
          ...(camera.ptz_features || []),
          ...(["home"].filter((feature) => !(camera.ptz_features || []).includes(feature))),
        ];
        const tile = el("liveWall")?.querySelector(
          `[data-camera-id="${camera.id}"]`,
        );
        const actions = tile?.querySelector(".wall-ptz-actions");
        if (actions && !actions.querySelector('[data-wall-ptz="home"]')) {
          const home = document.createElement("button");
          home.type = "button";
          home.dataset.wallPtz = "home";
          home.title = "Go to home position";
          home.setAttribute("aria-label", "Go to home position");
          home.textContent = "⌂";
          home.dataset.wallPtz = wallMainPreset(camera) ? "preset" : "home";
          home.addEventListener("click", () => sendWallPtz(
            camera,
            home.dataset.wallPtz,
            false,
            wallMainPreset(camera)?.token || "",
          ));
          actions.prepend(home);
        }
      }
    } catch (error) {
      showWallPtzStatus(camera, error.message, true);
    }
  }

  function showWallPtzStatus(camera, message, error = false) {
    const tile = el("liveWall")?.querySelector(
      `[data-camera-id="${camera.id}"]`,
    );
    if (!tile) return;
    let status = tile.querySelector(".wall-ptz-status");
    if (!status) {
      status = document.createElement("span");
      status.className = "wall-ptz-status";
      tile.appendChild(status);
    }
    status.textContent = message;
    status.classList.toggle("error", error);
    clearTimeout(status.hideTimer);
    status.hideTimer = setTimeout(() => status.remove(), 2500);
  }

  function syncWallTile(tile, camera) {
    tile.querySelector(".wall-tile-header strong").textContent = camera.name;
    const player = tile.querySelector("harpia-nvr-live-player");
    const empty = tile.querySelector(".wall-tile-empty");
    const label = tile.querySelector(".wall-tile-state");
    const relay = state.relays?.[camera.id];
    const status = cameraState(camera);

    if (!camera.enabled) {
      player.stop?.();
      player.dataset.stream = "";
      empty.hidden = false;
      empty.textContent = "Camera disabled";
      label.textContent = "disabled";
      return;
    }

    if (state.go2rtc?.running !== true || !relay?.stream || relay?.running === false) {
      player.stop?.();
      player.dataset.stream = "";
      empty.hidden = false;
      empty.textContent = "Stream recovering…";
      label.textContent = "recovering";
      return;
    }

    const stream = relay.stream;
    if (typeof player.start !== "function") {
      empty.hidden = false;
      empty.textContent = "Live player loading…";
      return;
    }

    if (player.dataset.stream !== stream || player.hidden) {
      player.dataset.stream = stream;
      player.start(stream);
    }
    const updateFit = () => fitWallVideo(player, tile);
    if (player.video && !player.video.dataset.wallFitBound) {
      player.video.dataset.wallFitBound = "true";
      player.video.addEventListener("loadedmetadata", updateFit);
      player.video.addEventListener("resize", updateFit);
    }
    updateFit();

    if (typeof applyMediaViewTransform === "function") {
      applyMediaViewTransform(player, camera, 1);
    }
    label.textContent = status.label;
  }

  function fitWallVideo(player, tile) {
    const video = player?.video;
    if (!video) return;
    const tileRect = tile.getBoundingClientRect();
    const videoAspect = video.videoWidth / video.videoHeight;
    const tileAspect = tileRect.width / tileRect.height;
    video.style.objectFit =
      Number.isFinite(videoAspect)
      && Number.isFinite(tileAspect)
      && Math.abs(videoAspect - tileAspect) / videoAspect < 0.005
        ? "cover"
        : "contain";
  }

  function stopWallPlayers() {
    const wall = el("liveWall");
    if (!wall) return;
    wall.querySelector(".wall-empty")?.remove();
    wall.querySelectorAll("harpia-nvr-live-player").forEach((player) => {
      player.stop?.();
      player.dataset.stream = "";
    });
  }

  function renderLiveWall() {
    if (activePage !== "live" && !kioskMode) return;

    const wall = el("liveWall");
    if (!wall) return;

    const layoutId = focusedWallCameraId ? "1x1" : currentWallLayout();
    const layout = wallLayouts[layoutId];
    wall.dataset.layout = layoutId;
    wall.style.gridTemplateColumns = `repeat(${layout.columns}, minmax(0, 1fr))`;
    wall.style.gridTemplateRows = `repeat(${layout.rows}, minmax(0, 1fr))`;
    fitWallToPanel(layout);

    const cameras = new Map((state.cameras || []).map((camera) => [String(camera.id), camera]));
    const slots = focusedWallCameraId
      ? [focusedWallCameraId]
      : selectedWallSlots();
    slots.forEach((cameraId, index) => {
      const camera = cameras.get(cameraId);
      let tile = wall.querySelector(`.wall-tile[data-wall-slot="${index}"]`);
      const matches = camera
        ? tile?.dataset.cameraId === cameraId
        : tile?.classList.contains("wall-tile-unassigned");
      if (!matches) {
        tile?.querySelector("harpia-nvr-live-player")?.stop?.();
        tile?.remove();
        tile = camera ? wallTile(camera) : emptyWallTile(index);
        tile.dataset.wallSlot = String(index);
      }
      const position = layout.tiles[index] || { row: 0, col: 0 };
      tile.style.gridRow = `${position.row + 1} / span ${position.rowSpan || 1}`;
      tile.style.gridColumn = `${position.col + 1} / span ${position.colSpan || 1}`;
      wall.appendChild(tile);
      const focusButton = tile.querySelector("[data-focus]");
      if (focusButton) {
        focusButton.textContent = focusedWallCameraId ? "◀ Back to wall" : "Expand";
        focusButton.title = focusedWallCameraId
          ? "Back to the camera wall (Esc or Backspace)"
          : "Focus this camera";
      }
      tile.classList.toggle("wall-tile-focused", Boolean(focusedWallCameraId));
      if (camera) syncWallTile(tile, camera);
    });
    wall.querySelectorAll(".wall-tile").forEach((tile) => {
      if (Number(tile.dataset.wallSlot) >= slots.length) {
        tile.querySelector("harpia-nvr-live-player")?.stop?.();
        tile.remove();
      }
    });
    updateWallControls();
  }

  function wallFullscreenActive() {
    const wall = el("liveWall");
    const fullscreenElement = document.fullscreenElement
      || document.webkitFullscreenElement
      || document.msFullscreenElement;
    return Boolean(wall && fullscreenElement === wall);
  }

  function fitWallToPanel(layout = wallLayouts[currentWallLayout()]) {
    const wall = el("liveWall");
    const panel = wall?.closest(".live-wall-panel");
    if (!wall || !panel || document.fullscreenElement === wall) return;
    const availableWidth = panel.clientWidth;
    const availableHeight = panel.clientHeight;
    if (!availableWidth || !availableHeight) return;
    const aspect = (layout.columns / layout.rows) * (16 / 9);
    const width = Math.min(availableWidth, availableHeight * aspect);
    const height = width / aspect;
    wall.style.width = `${Math.floor(width)}px`;
    wall.style.height = `${Math.floor(height)}px`;
  }

  function updateWallControls() {
    const pages = wallPageCount();
    const pageStatus = el("wallPageStatus");
    if (pageStatus) {
      pageStatus.textContent = focusedWallCameraId
        ? "Focused"
        : `${wallPage + 1} / ${pages}`;
    }
    if (el("wallPreviousPage")) el("wallPreviousPage").disabled = focusedWallCameraId || pages <= 1;
    if (el("wallNextPage")) el("wallNextPage").disabled = focusedWallCameraId || pages <= 1;
    if (el("wallExitFocus")) el("wallExitFocus").hidden = !focusedWallCameraId;
  }

  function changeWallPage(delta) {
    if (focusedWallCameraId) return;
    wallPage = (wallPage + delta + wallPageCount()) % wallPageCount();
    renderLiveWall();
  }

  function exitWallFocus() {
    focusedWallCameraId = "";
    renderLiveWall();
  }

  function rotationEnabled() {
    return safeStorageGet(wallRotationKey) === "1" || (kioskMode && safeStorageGet(wallRotationKey) !== "0");
  }

  function restartWallRotation() {
    if (wallRotationTimer) clearInterval(wallRotationTimer);
    wallRotationTimer = null;
    if (rotationEnabled() && wallPageCount() > 1) {
      wallRotationTimer = setInterval(() => {
        if (!document.hidden && !focusedWallCameraId) changeWallPage(1);
      }, 20000);
    }
    el("wallRotation")?.setAttribute(
      "aria-pressed",
      rotationEnabled() ? "true" : "false",
    );
  }

  async function toggleWallFullscreen() {
    const wall = el("liveWall");
    const fullscreenElement = document.fullscreenElement
      || document.webkitFullscreenElement
      || document.msFullscreenElement;
    try {
      if (fullscreenElement) {
        navigator.keyboard?.unlock?.();
        if (document.exitFullscreen) await document.exitFullscreen();
        else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
        else if (document.msExitFullscreen) document.msExitFullscreen();
      } else if (wall) {
        if (wall.requestFullscreen) await wall.requestFullscreen();
        else if (wall.webkitRequestFullscreen) wall.webkitRequestFullscreen();
        else if (wall.msRequestFullscreen) wall.msRequestFullscreen();
        // Chromium: let Esc reach the page so it can leave focus first.
        // (Holding Esc still exits fullscreen, per the browser's own rule.)
        navigator.keyboard?.lock?.(["Escape"]).catch(() => {});
      }
    } catch (_error) {
      // Fullscreen requires a direct user action and may be denied by the browser.
    }
  }

  function setKioskMode(enabled) {
    kioskMode = Boolean(enabled);
    document.body.classList.toggle("kiosk-wall", kioskMode);
    const button = el("openWallKiosk");
    if (button) {
      button.textContent = kioskMode ? "Exit kiosk" : "Kiosk";
      button.setAttribute(
        "aria-pressed",
        kioskMode ? "true" : "false",
      );
    }
    if (kioskMode) {
      navigate("live", { updateHash: false });
    } else if (!kioskRoute) {
      renderLiveWall();
    }
  }

  function startWallWatchdog() {
    if (wallWatchdogTimer) return;
    wallWatchdogTimer = setInterval(() => {
      if (activePage !== "live" && !kioskMode) return;
      const now = performance.now();
      el("liveWall")?.querySelectorAll("harpia-nvr-live-player").forEach((player) => {
        if (player.hidden || !player.dataset.stream) return;
        if (!player.dataset.lastProgressAt) {
          player.dataset.lastProgressAt = String(now);
          player.dataset.lastMediaTime = String(player.video?.currentTime || 0);
          return;
        }

        const video = player.video;
        const mediaTime = video?.currentTime;
        const previousTime = Number(player.dataset.lastMediaTime || 0);
        const previousProgress = Number(player.dataset.lastProgressAt || now);
        if (Number.isFinite(mediaTime) && (mediaTime !== previousTime || video?.paused)) {
          player.dataset.lastMediaTime = String(mediaTime);
          player.dataset.lastProgressAt = String(now);
          return;
        }
        const timeout = player.ready ? 8000 : 15000;
        if (now - previousProgress >= timeout && !document.hidden) {
          const stream = player.dataset.stream;
          player.stop?.();
          player.start?.(stream);
          player.dataset.lastProgressAt = String(now);
        }
      });
    }, 2000);
  }

  function revealStreamUrl() {
    const input = el("rtspUrl");
    const button = el("toggleRtspVisibility");
    if (!input || !button) return;

    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.textContent = show ? "Hide" : "Show";
    button.setAttribute("aria-pressed", show ? "true" : "false");
  }

  function render() {
    renderDashboard();
    renderWallCameraPicker();
    if (activePage === "live") {
      renderLiveWall();
    }
    if (!wallRotationTimer && rotationEnabled()) restartWallRotation();
  }

  function init() {
    if (kioskMode) {
      setKioskMode(true);
      const page = document.querySelector('[data-page="live"]');
      if (page) page.hidden = false;
      activePage = "live";
    }
    document.querySelectorAll("[data-page-target]").forEach((button) => {
      button.addEventListener("click", () => navigate(button.dataset.pageTarget));
    });
    document.addEventListener("click", (event) => {
      const link = event.target.closest?.("a[href^='#']");
      if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      navigate(link.getAttribute("href").slice(1));
    });

    const syncFromLocation = () => {
      if (normalizedPage(window.location.hash) !== activePage || window.location.hash.includes("?")) {
        navigate(window.location.hash.replace(/^#/, ""), { updateHash: false });
      }
    };
    window.addEventListener("hashchange", syncFromLocation);
    window.addEventListener("popstate", syncFromLocation);

    const layout = safeStorageGet(wallLayoutStorageKey);
    const restoredLayout = legacyLayoutValues[layout] || layout;
    if (restoredLayout && el("wallLayout")?.querySelector(`option[value="${restoredLayout}"]`)) {
      el("wallLayout").value = restoredLayout;
      if (restoredLayout !== layout) {
        safeStorageSet(wallLayoutStorageKey, restoredLayout);
      }
    }
    el("wallLayout")?.addEventListener("change", () => {
      safeStorageSet(wallLayoutStorageKey, el("wallLayout").value);
      wallPage = 0;
      focusedWallCameraId = "";
      renderWallCameraPicker();
      renderLiveWall();
      restartWallRotation();
    });
    el("wallPreviousPage")?.addEventListener("click", () => changeWallPage(-1));
    el("wallNextPage")?.addEventListener("click", () => changeWallPage(1));
    el("wallExitFocus")?.addEventListener("click", exitWallFocus);
    el("wallFullscreen")?.addEventListener("click", toggleWallFullscreen);
    el("openWallKiosk")?.addEventListener("click", () => {
      setKioskMode(!kioskMode);
    });
    el("wallRotation")?.addEventListener("click", () => {
      safeStorageSet(wallRotationKey, rotationEnabled() ? "0" : "1");
      restartWallRotation();
    });
    document.addEventListener("fullscreenchange", updateWallFullscreenButton);
    document.addEventListener("webkitfullscreenchange", updateWallFullscreenButton);
    document.addEventListener("keydown", (event) => {
      const typing = event.target.closest?.("input, textarea, select, [contenteditable]");
      if (event.key === "Backspace" && focusedWallCameraId && !typing) {
        event.preventDefault();
        exitWallFocus();
        return;
      }
      if (event.key !== "Escape") return;
      if (focusedWallCameraId) {
        event.preventDefault();
        exitWallFocus();
      } else if (wallFullscreenActive()) {
        toggleWallFullscreen();
      } else if (kioskMode) {
        setKioskMode(false);
      }
    });
    window.addEventListener("resize", () => {
      renderLiveWall();
    });
    document.addEventListener("keydown", (event) => {
      if ((event.key === "f" || event.key === "F") && kioskMode) {
        event.preventDefault();
        toggleWallFullscreen();
      }
    });

    el("toggleRtspVisibility")?.addEventListener("click", revealStreamUrl);

    navigate(kioskMode ? "live" : window.location.hash.replace(/^#/, ""), { updateHash: false });
    customElements.whenDefined("harpia-nvr-live-player").then(() => {
      if (activePage === "live") renderLiveWall();
    });

    render();
    startWallWatchdog();
    restartWallRotation();
  }

  function updateWallFullscreenButton() {
    const button = el("wallFullscreen");
    const fullscreen = document.fullscreenElement
      || document.webkitFullscreenElement
      || document.msFullscreenElement;
    if (!fullscreen) navigator.keyboard?.unlock?.();
    if (button) {
      button.textContent = fullscreen ? "Exit fullscreen" : "Fullscreen";
    }
    if (fullscreen) {
      const wall = el("liveWall");
      if (wall) {
        wall.style.width = "100%";
        wall.style.height = "100%";
      }
    } else {
      fitWallToPanel(
        wallLayouts[
          focusedWallCameraId ? "1x1" : currentWallLayout()
        ],
      );
    }
  }

  window.harpiaNvrUi = {
    render,
    navigate,
    stopWallPlayers,
    wallLayouts,
    wallPageSlice,
    fitWallToPanel,
  };

  document.addEventListener("DOMContentLoaded", init);
})();
