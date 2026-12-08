/* Harpia NVR — recordings player.
 *
 * A DVR-style player: pick up to four cameras and a day, scrub a zoomable
 * 24-hour timeline, and play continuously across segments. One clock drives
 * every camera; each camera lane double-buffers two <video> elements so the
 * next segment is already loaded when the current one ends.
 *
 * Times are the NVR's local wall clock (the same clock as segment names), so
 * "10:00" on the timeline is the moment the camera overlay shows 10:00.
 */
(() => {
  const DAY = 86400;
  const MAX_LANES = 4;
  const ZOOMS = [
    { label: "24h", span: DAY },
    { label: "6h", span: 6 * 3600 },
    { label: "1h", span: 3600 },
    { label: "15m", span: 900 },
    { label: "2m", span: 120 },
  ];
  const SPEEDS = [0.5, 1, 2, 4, 8, 16];
  const STORAGE_KEY = "harpia-nvr-playback";

  const el = (id) => document.getElementById(id);
  const pad = (value) => String(value).padStart(2, "0");

  // Elements positioned on the timeline are built with the DOM and styled
  // through CSSOM: the Content-Security-Policy forbids inline style="".
  function node(tag, className, { left, width, text, title } = {}) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (left !== undefined) element.style.left = `${left}%`;
    if (width !== undefined) element.style.width = `${width}%`;
    if (text !== undefined) element.textContent = text;
    if (title !== undefined) element.title = title;
    return element;
  }

  const player = {
    date: "",
    cameraIds: [],
    lanes: new Map(),
    timelines: new Map(),
    clock: 0, // seconds since local midnight of `date`
    playing: false,
    speed: 1,
    view: { start: 0, span: DAY },
    markIn: null,
    markOut: null,
    calendarMonth: "",
    calendarDays: {},
    lastFrame: 0,
    raf: 0,
    loadedDate: "",
    initialized: false,
    activeRequest: 0,
  };

  // ----- time helpers ----------------------------------------------------
  function todayLocal() {
    const now = new Date();
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  }

  function shiftDate(date, days) {
    const [y, m, d] = date.split("-").map(Number);
    const value = new Date(y, m - 1, d + days);
    return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`;
  }

  function clockLabel(seconds, withSeconds = true) {
    const value = Math.max(0, Math.min(DAY, Math.round(seconds)));
    const h = Math.floor(value / 3600);
    const m = Math.floor((value % 3600) / 60);
    const s = value % 60;
    return withSeconds ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(h)}:${pad(m)}`;
  }

  function localStamp(date, seconds) {
    return `${date}T${clockLabel(seconds)}`;
  }

  function parseStamp(value) {
    const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(value || ""));
    if (!match) return null;
    return {
      date: match[1],
      seconds: Number(match[2]) * 3600 + Number(match[3]) * 60 + Number(match[4] || 0),
    };
  }

  function longDate(date) {
    const [y, m, d] = date.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(undefined, {
      weekday: "short",
      day: "2-digit",
      month: "short",
      year: "numeric",
    });
  }

  // ----- persistence ----------------------------------------------------
  function savePreferences() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ cameraIds: player.cameraIds, speed: player.speed }));
    } catch (_error) {
      // Preferences are optional.
    }
  }

  function loadPreferences() {
    try {
      const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      if (Array.isArray(value.cameraIds)) player.cameraIds = value.cameraIds.slice(0, MAX_LANES);
      if (SPEEDS.includes(value.speed)) player.speed = value.speed;
    } catch (_error) {
      // Ignore corrupt preferences.
    }
  }

  // ----- data -----------------------------------------------------------
  function camerasAvailable() {
    return state.cameras || [];
  }

  function cameraById(id) {
    return camerasAvailable().find((camera) => camera.id === id) || null;
  }

  async function loadTimelines() {
    const request = ++player.activeRequest;
    const date = player.date;
    const results = await Promise.all(
      player.cameraIds.map((id) =>
        api(`/api/timeline?camera_id=${encodeURIComponent(id)}&date=${encodeURIComponent(date)}`)
          .then((data) => [id, data])
          .catch((error) => [id, { error: error.message, segments: [], spans: [], events: [] }]),
      ),
    );
    if (request !== player.activeRequest) return false;
    player.timelines = new Map(results);
    player.loadedDate = date;
    return true;
  }

  async function loadCalendar(month) {
    player.calendarMonth = month;
    const ids = player.cameraIds.length ? player.cameraIds : [];
    const merged = {};
    await Promise.all(
      ids.map((id) =>
        api(`/api/recording-days?camera_id=${encodeURIComponent(id)}&month=${month}`)
          .then((data) => {
            Object.entries(data.days || {}).forEach(([day, seconds]) => {
              merged[day] = Math.max(merged[day] || 0, seconds);
            });
          })
          .catch(() => {}),
      ),
    );
    player.calendarDays = merged;
    renderCalendar();
  }

  function segmentAt(cameraId, seconds) {
    const timeline = player.timelines.get(cameraId);
    if (!timeline) return null;
    const segments = timeline.segments || [];
    for (let index = 0; index < segments.length; index += 1) {
      const segment = segments[index];
      if (seconds >= segment.offset && seconds < segment.offset + segment.duration) {
        return { segment, index };
      }
    }
    return null;
  }

  function nextRecordedTime(after) {
    let best = null;
    player.cameraIds.forEach((id) => {
      (player.timelines.get(id)?.spans || []).forEach(([start, end]) => {
        if (end > after + 0.5) {
          const candidate = Math.max(start, after);
          if (best === null || candidate < best) best = candidate;
        }
      });
    });
    return best;
  }

  function previousRecordedTime(before) {
    let best = null;
    player.cameraIds.forEach((id) => {
      (player.timelines.get(id)?.spans || []).forEach(([start, end]) => {
        if (start < before - 0.5) {
          const candidate = Math.min(end - 1, before);
          if (best === null || candidate > best) best = candidate;
        }
      });
    });
    return best;
  }

  function lastRecordedTime() {
    let latest = null;
    player.cameraIds.forEach((id) => {
      const spans = player.timelines.get(id)?.spans || [];
      if (spans.length) {
        const end = spans[spans.length - 1][1];
        if (latest === null || end > latest) latest = end;
      }
    });
    return latest;
  }

  // ----- lanes (one per camera) ----------------------------------------
  function createLane(cameraId) {
    const camera = cameraById(cameraId);
    const tile = document.createElement("article");
    tile.className = "pb-tile";
    tile.dataset.cameraId = cameraId;
    tile.innerHTML = `
      <video playsinline muted preload="auto"></video>
      <video playsinline muted preload="auto" hidden></video>
      <div class="pb-tile-overlay">
        <strong>${escapeHtml(camera?.name || cameraId)}</strong>
        <span class="pb-tile-time"></span>
      </div>
      <div class="pb-tile-empty" hidden>No recording at this time</div>
      <div class="pb-tile-actions">
        <button type="button" data-lane-snapshot title="Save a still image">Snapshot</button>
        <button type="button" data-lane-download title="Download the current segment">Segment</button>
        <button type="button" data-lane-solo title="Show only this camera">Solo</button>
      </div>
    `;
    const videos = Array.from(tile.querySelectorAll("video"));
    const lane = { cameraId, tile, videos, active: 0, file: "", nextFile: "", camera };
    videos.forEach((video) => {
      video.addEventListener("ended", () => onLaneEnded(lane));
      video.addEventListener("error", () => {
        if (video === activeVideo(lane)) lane.file = "";
      });
    });
    tile.querySelector("[data-lane-snapshot]").addEventListener("click", () => snapshot(lane));
    tile.querySelector("[data-lane-download]").addEventListener("click", () => downloadSegment(lane));
    tile.querySelector("[data-lane-solo]").addEventListener("click", () => {
      player.cameraIds = [cameraId];
      savePreferences();
      rebuild({ keepClock: true });
    });
    tile.addEventListener("dblclick", () => {
      tile.classList.toggle("pb-tile-expanded");
    });
    if (camera && typeof applyMediaViewTransform === "function") {
      videos.forEach((video) => applyMediaViewTransform(video, camera, 1));
    }
    return lane;
  }

  function activeVideo(lane) {
    return lane.videos[lane.active];
  }

  function standbyVideo(lane) {
    return lane.videos[1 - lane.active];
  }

  function mediaUrl(cameraId, file) {
    return `/media/${encodeURIComponent(cameraId)}/${encodeURIComponent(file)}`;
  }

  function showLaneEmpty(lane, empty) {
    lane.tile.querySelector(".pb-tile-empty").hidden = !empty;
    lane.tile.classList.toggle("pb-tile-gap", empty);
  }

  // Put a lane's video on the segment covering `seconds` and seek into it.
  function syncLane(lane, seconds, { force = false } = {}) {
    const found = segmentAt(lane.cameraId, seconds);
    if (!found) {
      lane.file = "";
      activeVideo(lane).pause();
      showLaneEmpty(lane, true);
      return;
    }
    showLaneEmpty(lane, false);
    const { segment, index } = found;
    const offset = Math.max(0, seconds - segment.offset);
    let video = activeVideo(lane);
    if (lane.file !== segment.file) {
      const standby = standbyVideo(lane);
      if (lane.nextFile === segment.file && standby.readyState >= 1) {
        // The next segment was preloaded: swap buffers.
        lane.active = 1 - lane.active;
        video.pause();
        video.hidden = true;
        video = standby;
        video.hidden = false;
      } else {
        video.src = mediaUrl(lane.cameraId, segment.file);
      }
      lane.file = segment.file;
      lane.nextFile = "";
      seekVideo(video, offset);
      preloadNext(lane, index);
    } else if (force || Math.abs((video.currentTime || 0) - offset) > 0.6 * Math.max(1, player.speed)) {
      seekVideo(video, offset);
    }
    video.playbackRate = player.speed;
    if (player.playing && video.paused) video.play().catch(() => {});
    if (!player.playing && !video.paused) video.pause();
  }

  function seekVideo(video, offset) {
    const apply = () => {
      try {
        video.currentTime = Math.min(offset, Math.max(0, (video.duration || offset + 1) - 0.05));
      } catch (_error) {
        // Seeking before metadata is ready is retried on loadedmetadata.
      }
    };
    if (video.readyState >= 1) apply();
    else video.addEventListener("loadedmetadata", apply, { once: true });
  }

  function preloadNext(lane, index) {
    const segments = player.timelines.get(lane.cameraId)?.segments || [];
    const next = segments[index + 1];
    if (!next) return;
    const standby = standbyVideo(lane);
    standby.hidden = true;
    standby.pause();
    standby.src = mediaUrl(lane.cameraId, next.file);
    standby.load();
    lane.nextFile = next.file;
  }

  function onLaneEnded(lane) {
    const found = segmentAt(lane.cameraId, player.clock);
    if (found && found.segment.file === lane.file) {
      // Ended slightly early: move the clock to the segment end.
      player.clock = found.segment.offset + found.segment.duration + 0.01;
    }
    tickLanes(true);
  }

  // ----- clock ---------------------------------------------------------
  function primaryLane() {
    for (const id of player.cameraIds) {
      const lane = player.lanes.get(id);
      if (lane?.file && !activeVideo(lane).paused) return lane;
    }
    return null;
  }

  function frame(now) {
    player.raf = requestAnimationFrame(frame);
    const elapsed = player.lastFrame ? (now - player.lastFrame) / 1000 : 0;
    player.lastFrame = now;
    if (!player.playing) return;

    const lane = primaryLane();
    if (lane) {
      const found = segmentAt(lane.cameraId, player.clock);
      const video = activeVideo(lane);
      if (found && found.segment.file === lane.file && Number.isFinite(video.currentTime)) {
        player.clock = found.segment.offset + video.currentTime;
      } else {
        player.clock += elapsed * player.speed;
      }
    } else {
      player.clock += elapsed * player.speed;
    }

    if (player.clock >= DAY) {
      moveToDate(shiftDate(player.date, 1), 0);
      return;
    }
    tickLanes(false);
    renderClock();
  }

  function tickLanes(force) {
    const anyRecording = player.cameraIds.some((id) => segmentAt(id, player.clock));
    if (!anyRecording && player.playing) {
      const next = nextRecordedTime(player.clock);
      if (next === null) {
        pause();
        setStatus("End of recording for this day.");
        return;
      }
      if (next > player.clock) {
        setStatus(`Skipped a gap to ${clockLabel(next)}.`);
        player.clock = next;
        force = true;
      }
    }
    player.lanes.forEach((lane) => syncLane(lane, player.clock, { force }));
  }

  function play() {
    if (!player.cameraIds.length) return;
    player.playing = true;
    player.lastFrame = 0;
    if (!player.cameraIds.some((id) => segmentAt(id, player.clock))) {
      const next = nextRecordedTime(player.clock);
      if (next !== null) player.clock = next;
    }
    tickLanes(true);
    renderTransport();
  }

  function pause() {
    player.playing = false;
    player.lanes.forEach((lane) => activeVideo(lane).pause());
    renderTransport();
  }

  function togglePlay() {
    if (player.playing) pause();
    else play();
  }

  function seek(seconds, { date } = {}) {
    if (date && date !== player.date) {
      moveToDate(date, seconds);
      return;
    }
    if (seconds < 0) {
      moveToDate(shiftDate(player.date, -1), DAY + seconds);
      return;
    }
    if (seconds >= DAY) {
      moveToDate(shiftDate(player.date, 1), seconds - DAY);
      return;
    }
    player.clock = seconds;
    keepPlayheadVisible();
    player.lanes.forEach((lane) => syncLane(lane, player.clock, { force: true }));
    renderClock();
    renderTimeline();
  }

  function step(delta) {
    seek(player.clock + delta);
  }

  function jumpToEvent(direction) {
    const events = [];
    player.cameraIds.forEach((id) => {
      (player.timelines.get(id)?.events || []).forEach((event) => events.push(event.offset));
    });
    events.sort((a, b) => a - b);
    const target = direction > 0
      ? events.find((offset) => offset > player.clock + 1)
      : [...events].reverse().find((offset) => offset < player.clock - 1);
    if (target === undefined) {
      setStatus(direction > 0 ? "No later event on this day." : "No earlier event on this day.");
      return;
    }
    seek(Math.max(0, target - 5));
  }

  function jumpToRecording(direction) {
    const target = direction > 0 ? nextRecordedTime(player.clock + 1) : previousRecordedTime(player.clock);
    if (target === null) {
      setStatus("No more recording on this day.");
      return;
    }
    seek(target);
  }

  async function moveToDate(date, seconds) {
    const wasPlaying = player.playing;
    pause();
    player.date = date;
    player.clock = Math.max(0, Math.min(DAY - 1, seconds));
    if (el("pbDate")) el("pbDate").value = date;
    setStatus("Loading…");
    if (!(await loadTimelines())) return;
    setStatus("");
    renderAll();
    player.lanes.forEach((lane) => syncLane(lane, player.clock, { force: true }));
    const month = date.slice(0, 7);
    if (month !== player.calendarMonth) loadCalendar(month);
    if (wasPlaying) play();
  }

  // ----- actions -------------------------------------------------------
  function snapshot(lane) {
    const video = activeVideo(lane);
    if (!lane.file || !video.videoWidth) {
      setStatus("No frame to capture at this time.");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    canvas.toBlob((blob) => {
      if (!blob) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `${(lane.camera?.slug || lane.cameraId)}-${player.date}_${clockLabel(player.clock).replaceAll(":", "")}.png`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    }, "image/png");
  }

  function downloadSegment(lane) {
    if (!lane.file) {
      setStatus("No segment at this time.");
      return;
    }
    const link = document.createElement("a");
    link.href = `${mediaUrl(lane.cameraId, lane.file)}?download=1`;
    link.download = "";
    link.click();
  }

  function setMark(which) {
    if (which === "in") player.markIn = player.clock;
    else player.markOut = player.clock;
    if (player.markIn !== null && player.markOut !== null && player.markOut < player.markIn) {
      [player.markIn, player.markOut] = [player.markOut, player.markIn];
    }
    renderMarks();
    renderTimeline();
  }

  function clearMarks() {
    player.markIn = null;
    player.markOut = null;
    renderMarks();
    renderTimeline();
  }

  async function exportClip() {
    if (!player.cameraIds.length) return;
    let start = player.markIn;
    let end = player.markOut;
    if (start === null || end === null) {
      start = Math.max(0, player.clock - 30);
      end = Math.min(DAY - 1, player.clock + 30);
      setStatus("No in/out marks: exporting one minute around the playhead.");
    }
    if (end - start > 7200) {
      setStatus("Clips are limited to 2 hours.");
      return;
    }
    const button = el("pbExport");
    button.disabled = true;
    const results = el("pbExports");
    try {
      for (const cameraId of player.cameraIds) {
        const camera = cameraById(cameraId);
        const item = document.createElement("li");
        item.textContent = `${camera?.name || cameraId}: preparing ${clockLabel(start)}–${clockLabel(end)}…`;
        results.prepend(item);
        try {
          const info = await api("/api/exports", {
            method: "POST",
            body: JSON.stringify({
              camera_id: cameraId,
              start: localStamp(player.date, start),
              end: localStamp(player.date, end),
            }),
          });
          item.innerHTML = `
            <strong>${escapeHtml(camera?.name || cameraId)}</strong>
            ${clockLabel(start)}–${clockLabel(end)} · ${formatBytes(info.size)}
            <a href="${info.url}" download>Download</a>
          `;
        } catch (error) {
          item.textContent = `${camera?.name || cameraId}: ${error.message}`;
          item.className = "error";
        }
      }
    } finally {
      button.disabled = false;
    }
  }

  // ----- rendering -----------------------------------------------------
  function setStatus(message) {
    const target = el("pbStatus");
    if (target) target.textContent = message || "";
  }

  function renderCameraPicker() {
    const target = el("pbCameraList");
    if (!target) return;
    const cameras = camerasAvailable();
    target.innerHTML = "";
    if (!cameras.length) {
      target.innerHTML = '<p class="muted">No cameras available.</p>';
      return;
    }
    cameras.forEach((camera) => {
      const label = document.createElement("label");
      label.className = "pb-camera-option";
      const checked = player.cameraIds.includes(camera.id);
      label.innerHTML = `
        <input type="checkbox" value="${escapeHtml(camera.id)}" ${checked ? "checked" : ""} />
        <span>${escapeHtml(camera.name)}</span>
      `;
      const input = label.querySelector("input");
      input.disabled = !checked && player.cameraIds.length >= MAX_LANES;
      input.addEventListener("change", () => {
        if (input.checked) {
          if (player.cameraIds.length >= MAX_LANES) {
            input.checked = false;
            return;
          }
          player.cameraIds.push(camera.id);
        } else {
          player.cameraIds = player.cameraIds.filter((id) => id !== camera.id);
        }
        savePreferences();
        rebuild({ keepClock: true });
      });
      target.appendChild(label);
    });
    const hint = el("pbCameraHint");
    if (hint) hint.textContent = `${player.cameraIds.length} of ${MAX_LANES} selected · synchronized playback`;
  }

  function renderCalendar() {
    const target = el("pbCalendar");
    if (!target || !player.calendarMonth) return;
    const [year, month] = player.calendarMonth.split("-").map(Number);
    const first = new Date(year, month - 1, 1);
    const days = new Date(year, month, 0).getDate();
    const leading = (first.getDay() + 6) % 7; // Monday first
    const title = first.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    const today = todayLocal();
    const cells = [];
    for (let index = 0; index < leading; index += 1) cells.push('<span class="pb-day pb-day-blank"></span>');
    for (let day = 1; day <= days; day += 1) {
      const date = `${player.calendarMonth}-${pad(day)}`;
      const seconds = player.calendarDays[date] || 0;
      const level = seconds === 0 ? 0 : seconds > 72000 ? 3 : seconds > 21600 ? 2 : 1;
      const classes = [
        "pb-day",
        `pb-day-l${level}`,
        date === player.date ? "pb-day-selected" : "",
        date === today ? "pb-day-today" : "",
      ].join(" ");
      cells.push(
        `<button type="button" class="${classes}" data-date="${date}" ${level ? "" : "data-empty"} title="${level ? `${Math.round(seconds / 3600)} h recorded` : "No recording"}">${day}</button>`,
      );
    }
    target.innerHTML = `
      <div class="pb-calendar-head">
        <button type="button" data-month="-1" aria-label="Previous month">‹</button>
        <strong>${escapeHtml(title)}</strong>
        <button type="button" data-month="1" aria-label="Next month">›</button>
      </div>
      <div class="pb-calendar-grid">
        ${["M", "T", "W", "T", "F", "S", "S"].map((day) => `<span class="pb-weekday">${day}</span>`).join("")}
        ${cells.join("")}
      </div>
    `;
    target.querySelectorAll("[data-date]").forEach((button) => {
      button.addEventListener("click", () => moveToDate(button.dataset.date, player.clock));
    });
    target.querySelectorAll("[data-month]").forEach((button) => {
      button.addEventListener("click", () => {
        const value = new Date(year, month - 1 + Number(button.dataset.month), 1);
        loadCalendar(`${value.getFullYear()}-${pad(value.getMonth() + 1)}`);
      });
    });
  }

  function renderGrid() {
    const grid = el("pbGrid");
    if (!grid) return;
    grid.dataset.count = String(player.cameraIds.length);
    player.lanes.forEach((lane, id) => {
      if (!player.cameraIds.includes(id)) {
        lane.videos.forEach((video) => {
          video.pause();
          video.removeAttribute("src");
          video.load();
        });
        lane.tile.remove();
        player.lanes.delete(id);
      }
    });
    if (!player.cameraIds.length) {
      grid.innerHTML = '<div class="pb-empty">Choose up to four cameras to start playback.</div>';
      return;
    }
    grid.querySelector(".pb-empty")?.remove();
    player.cameraIds.forEach((id) => {
      let lane = player.lanes.get(id);
      if (!lane) {
        lane = createLane(id);
        player.lanes.set(id, lane);
      }
      grid.appendChild(lane.tile);
    });
  }

  function renderClock() {
    const clock = el("pbClock");
    if (clock) clock.textContent = clockLabel(player.clock);
    const date = el("pbClockDate");
    if (date) date.textContent = longDate(player.date);
    player.lanes.forEach((lane) => {
      lane.tile.querySelector(".pb-tile-time").textContent = `${player.date} ${clockLabel(player.clock)}`;
    });
    renderPlayhead();
  }

  function renderTransport() {
    const button = el("pbPlay");
    if (button) {
      button.textContent = player.playing ? "❚❚" : "▶";
      button.setAttribute("aria-label", player.playing ? "Pause" : "Play");
      button.title = player.playing ? "Pause (Space)" : "Play (Space)";
    }
    const speed = el("pbSpeed");
    if (speed) speed.value = String(player.speed);
  }

  function renderMarks() {
    const target = el("pbMarks");
    if (!target) return;
    const markIn = player.markIn === null ? "--:--:--" : clockLabel(player.markIn);
    const markOut = player.markOut === null ? "--:--:--" : clockLabel(player.markOut);
    target.textContent = `In ${markIn} · Out ${markOut}`;
  }

  function keepPlayheadVisible() {
    const { start, span } = player.view;
    if (player.clock < start || player.clock > start + span) {
      player.view.start = Math.max(0, Math.min(DAY - span, player.clock - span / 2));
    }
  }

  function timeToPercent(seconds) {
    return ((seconds - player.view.start) / player.view.span) * 100;
  }

  function tickStep(span) {
    const steps = [60, 300, 600, 900, 1800, 3600, 7200, 10800];
    return steps.find((value) => span / value <= 12) || 10800;
  }

  function renderTimeline() {
    const lanesTarget = el("pbTimelineLanes");
    const ticks = el("pbTimelineTicks");
    if (!lanesTarget || !ticks) return;
    const { start, span } = player.view;
    const end = start + span;

    const stepSize = span <= 120 ? 10 : span <= 900 ? 60 : tickStep(span);
    const first = Math.ceil(start / stepSize) * stepSize;
    ticks.replaceChildren();
    for (let value = first; value <= end; value += stepSize) {
      ticks.appendChild(node("span", "pb-tick", {
        left: timeToPercent(value),
        text: clockLabel(value, stepSize < 60),
      }));
    }

    lanesTarget.replaceChildren();
    player.cameraIds.forEach((id) => {
      const timeline = player.timelines.get(id) || { spans: [], events: [] };
      const lane = node("div", "pb-lane");
      lane.appendChild(node("span", "pb-lane-name", { text: cameraById(id)?.name || id }));
      const track = node("div", "pb-lane-track");
      (timeline.spans || [])
        .filter(([a, b]) => b > start && a < end)
        .forEach(([a, b]) => {
          const left = Math.max(0, timeToPercent(a));
          const right = Math.min(100, timeToPercent(b));
          track.appendChild(node("span", "pb-span", { left, width: Math.max(0.15, right - left) }));
        });
      (timeline.events || [])
        .filter((event) => event.offset >= start && event.offset <= end)
        .forEach((event) => {
          const kind = event.kind === "detection" || /detection|motion|person/i.test(event.message)
            ? "detection"
            : ["error", "warn"].includes(event.level) ? event.level : "info";
          track.appendChild(node("span", `pb-event pb-event-${kind}`, {
            left: timeToPercent(event.offset),
            title: `${clockLabel(event.offset)} · ${event.message}`,
          }));
        });
      lane.appendChild(track);
      if (timeline.error) lane.title = timeline.error;
      lanesTarget.appendChild(lane);
    });

    const selection = el("pbSelection");
    if (selection) {
      if (player.markIn !== null && player.markOut !== null) {
        selection.hidden = false;
        const left = Math.max(0, timeToPercent(player.markIn));
        const right = Math.min(100, timeToPercent(player.markOut));
        selection.style.left = `${left}%`;
        selection.style.width = `${Math.max(0, right - left)}%`;
      } else {
        selection.hidden = true;
      }
    }

    document.querySelectorAll("[data-pb-zoom]").forEach((button) => {
      button.classList.toggle("active", Number(button.dataset.pbZoom) === player.view.span);
    });
    renderPlayhead();
  }

  function renderPlayhead() {
    const playhead = el("pbPlayhead");
    if (!playhead) return;
    const percent = timeToPercent(player.clock);
    playhead.hidden = percent < 0 || percent > 100;
    playhead.style.left = `${percent}%`;
    const label = playhead.querySelector("span");
    if (label) label.textContent = clockLabel(player.clock);
  }

  function renderSummary() {
    const target = el("pbSummary");
    if (!target) return;
    const parts = player.cameraIds.map((id) => {
      const timeline = player.timelines.get(id);
      const name = cameraById(id)?.name || id;
      if (!timeline) return `${escapeHtml(name)}: loading`;
      if (timeline.error) return `${escapeHtml(name)}: ${escapeHtml(timeline.error)}`;
      const hours = (timeline.recorded_seconds || 0) / 3600;
      return `${escapeHtml(name)}: ${hours >= 1 ? `${hours.toFixed(1)} h` : `${Math.round(hours * 60)} min`} recorded`;
    });
    target.innerHTML = parts.join(" · ");
  }

  function renderAll() {
    renderCameraPicker();
    renderGrid();
    renderTimeline();
    renderSummary();
    renderClock();
    renderTransport();
    renderMarks();
    renderCalendar();
  }

  async function rebuild({ keepClock = false } = {}) {
    const wasPlaying = player.playing;
    pause();
    renderCameraPicker();
    renderGrid();
    if (!player.cameraIds.length) {
      player.timelines = new Map();
      renderTimeline();
      renderSummary();
      return;
    }
    setStatus("Loading…");
    if (!(await loadTimelines())) return;
    setStatus("");
    if (!keepClock) {
      const latest = lastRecordedTime();
      player.clock = latest !== null ? Math.max(0, latest - 60) : player.clock;
    }
    keepPlayheadVisible();
    renderAll();
    loadCalendar(player.date.slice(0, 7));
    player.lanes.forEach((lane) => syncLane(lane, player.clock, { force: true }));
    if (wasPlaying) play();
  }

  // ----- timeline interaction -----------------------------------------
  function timeFromPointer(event) {
    const track = el("pbTimelineLanes");
    const rect = track.getBoundingClientRect();
    const nameWidth = Number(getComputedStyle(track).getPropertyValue("--pb-name-width").replace("px", "")) || 0;
    const x = event.clientX - rect.left - nameWidth;
    const width = rect.width - nameWidth;
    const ratio = Math.min(1, Math.max(0, x / width));
    return player.view.start + ratio * player.view.span;
  }

  function setZoom(span, center = player.clock) {
    player.view.span = span;
    player.view.start = Math.max(0, Math.min(DAY - span, center - span / 2));
    renderTimeline();
  }

  function bindTimeline() {
    const area = el("pbTimeline");
    if (!area) return;
    let drag = null;

    area.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button")) return;
      area.setPointerCapture(event.pointerId);
      drag = { x: event.clientX, start: player.view.start, moved: false, shift: event.shiftKey, from: timeFromPointer(event) };
    });
    area.addEventListener("pointermove", (event) => {
      const hover = el("pbHover");
      const time = timeFromPointer(event);
      if (hover) {
        hover.hidden = false;
        hover.style.left = `${timeToPercent(time)}%`;
        hover.textContent = clockLabel(time);
      }
      if (!drag) return;
      const dx = event.clientX - drag.x;
      if (Math.abs(dx) > 3) drag.moved = true;
      if (!drag.moved) return;
      if (drag.shift) {
        player.markIn = Math.min(drag.from, time);
        player.markOut = Math.max(drag.from, time);
        renderMarks();
        renderTimeline();
        return;
      }
      const width = area.getBoundingClientRect().width || 1;
      const delta = (-dx / width) * player.view.span;
      player.view.start = Math.max(0, Math.min(DAY - player.view.span, drag.start + delta));
      renderTimeline();
    });
    area.addEventListener("pointerleave", () => {
      const hover = el("pbHover");
      if (hover) hover.hidden = true;
    });
    const finish = (event) => {
      if (!drag) return;
      if (!drag.moved) seek(timeFromPointer(event));
      drag = null;
    };
    area.addEventListener("pointerup", finish);
    area.addEventListener("pointercancel", () => {
      drag = null;
    });
    area.addEventListener(
      "wheel",
      (event) => {
        event.preventDefault();
        const index = ZOOMS.findIndex((zoom) => zoom.span === player.view.span);
        const nextIndex = Math.max(0, Math.min(ZOOMS.length - 1, index + (event.deltaY < 0 ? 1 : -1)));
        if (nextIndex !== index) setZoom(ZOOMS[nextIndex].span, timeFromPointer(event));
      },
      { passive: false },
    );
  }

  function bindKeyboard() {
    document.addEventListener("keydown", (event) => {
      if (document.querySelector('[data-page="recordings"]')?.hidden) return;
      if (event.target.closest?.("input, select, textarea, [contenteditable]")) return;
      const big = event.shiftKey ? 60 : 10;
      switch (event.key) {
        case " ":
          event.preventDefault();
          togglePlay();
          break;
        case "ArrowLeft":
          event.preventDefault();
          step(-big);
          break;
        case "ArrowRight":
          event.preventDefault();
          step(big);
          break;
        case ",":
          step(-1);
          break;
        case ".":
          step(1);
          break;
        case "[":
          setMark("in");
          break;
        case "]":
          setMark("out");
          break;
        case "+":
        case "=": {
          const index = ZOOMS.findIndex((zoom) => zoom.span === player.view.span);
          if (index < ZOOMS.length - 1) setZoom(ZOOMS[index + 1].span);
          break;
        }
        case "-": {
          const index = ZOOMS.findIndex((zoom) => zoom.span === player.view.span);
          if (index > 0) setZoom(ZOOMS[index - 1].span);
          break;
        }
        default:
      }
    });
  }

  function bindControls() {
    el("pbPlay")?.addEventListener("click", togglePlay);
    document.querySelectorAll("[data-pb-step]").forEach((button) => {
      button.addEventListener("click", () => step(Number(button.dataset.pbStep)));
    });
    el("pbSpeed")?.addEventListener("change", (event) => {
      player.speed = Number(event.target.value) || 1;
      savePreferences();
      player.lanes.forEach((lane) => {
        activeVideo(lane).playbackRate = player.speed;
      });
    });
    el("pbPrevEvent")?.addEventListener("click", () => jumpToEvent(-1));
    el("pbNextEvent")?.addEventListener("click", () => jumpToEvent(1));
    el("pbPrevRecording")?.addEventListener("click", () => jumpToRecording(-1));
    el("pbNextRecording")?.addEventListener("click", () => jumpToRecording(1));
    el("pbMarkIn")?.addEventListener("click", () => setMark("in"));
    el("pbMarkOut")?.addEventListener("click", () => setMark("out"));
    el("pbClearMarks")?.addEventListener("click", clearMarks);
    el("pbExport")?.addEventListener("click", exportClip);
    el("pbDate")?.addEventListener("change", (event) => {
      if (event.target.value) moveToDate(event.target.value, player.clock);
    });
    el("pbPrevDay")?.addEventListener("click", () => moveToDate(shiftDate(player.date, -1), player.clock));
    el("pbNextDay")?.addEventListener("click", () => moveToDate(shiftDate(player.date, 1), player.clock));
    el("pbGoTo")?.addEventListener("submit", (event) => {
      event.preventDefault();
      const value = el("pbGoToTime").value;
      const match = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(value);
      if (!match) return;
      seek(Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3] || 0));
    });
    el("pbLatest")?.addEventListener("click", async () => {
      if (player.date !== todayLocal()) await moveToDate(todayLocal(), 0);
      else await loadTimelines();
      const latest = lastRecordedTime();
      if (latest !== null) seek(Math.max(0, latest - 30));
      renderTimeline();
    });
    document.querySelectorAll("[data-pb-zoom]").forEach((button) => {
      button.addEventListener("click", () => setZoom(Number(button.dataset.pbZoom)));
    });
    bindTimeline();
    bindKeyboard();
  }

  // ----- lifecycle -----------------------------------------------------
  function validCameraIds(ids) {
    const known = new Set(camerasAvailable().map((camera) => camera.id));
    return ids.filter((id) => known.has(id)).slice(0, MAX_LANES);
  }

  async function open(query) {
    if (!player.initialized) {
      player.initialized = true;
      loadPreferences();
      bindControls();
      player.date = todayLocal();
      if (el("pbDate")) el("pbDate").value = player.date;
      player.raf = requestAnimationFrame(frame);
    }
    const requestedCamera = query?.get("camera");
    const at = parseStamp(query?.get("at"));
    player.cameraIds = validCameraIds(player.cameraIds);
    if (requestedCamera && cameraById(requestedCamera)) {
      if (!player.cameraIds.includes(requestedCamera)) {
        player.cameraIds = [requestedCamera, ...player.cameraIds].slice(0, MAX_LANES);
      }
    }
    if (!player.cameraIds.length) {
      player.cameraIds = camerasAvailable().slice(0, 1).map((camera) => camera.id);
    }
    if (at) {
      player.date = at.date;
      if (el("pbDate")) el("pbDate").value = at.date;
      player.clock = Math.max(0, at.seconds - 5);
      player.view.span = 3600;
      await rebuild({ keepClock: true });
      setZoom(900, player.clock);
      return;
    }
    await rebuild({ keepClock: player.loadedDate === player.date && player.clock > 0 });
  }

  function close() {
    pause();
  }

  document.addEventListener("harpia:navigate", (event) => {
    if (event.detail.page === "recordings") {
      const run = () => open(event.detail.query).catch((error) => setStatus(error.message));
      if (camerasAvailable().length) run();
      else document.addEventListener("harpia:status", run, { once: true });
    } else if (player.initialized) {
      close();
    }
  });

  document.addEventListener("harpia:status", () => {
    if (!player.initialized || document.querySelector('[data-page="recordings"]')?.hidden) return;
    const before = player.cameraIds.join();
    player.cameraIds = validCameraIds(player.cameraIds);
    if (player.cameraIds.join() !== before) rebuild({ keepClock: true });
    else renderCameraPicker();
  });

  document.addEventListener("harpia:camera-event", (event) => {
    if (!player.initialized || player.date !== todayLocal()) return;
    if (player.cameraIds.includes(event.detail?.camera_id)) {
      loadTimelines().then((changed) => {
        if (changed) {
          renderTimeline();
          renderSummary();
        }
      });
    }
  });

  window.harpiaPlayback = { open, seek, play, pause, state: player };
})();
