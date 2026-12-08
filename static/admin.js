// Administrator panels: system health, integration token, notifications.
(function () {
  const el = (id) => document.getElementById(id);
  const notify = { settings: null, loaded: false };

  // ---------------------------------------------------------------- health
  function duration(seconds) {
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor((seconds % 86400) / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    if (days) return `${days}d ${hours}h`;
    if (hours) return `${hours}h ${minutes}m`;
    return `${minutes}m`;
  }

  function fact(list, label, value) {
    const pair = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    pair.append(dt, dd);
    list.appendChild(pair);
  }

  async function loadHealth() {
    if (!can("manage_settings")) return;
    try {
      const health = await api("/api/system/health");
      el("healthSummary").textContent = `Harpia NVR ${health.version} · up ${duration(health.uptime_seconds || 0)}`;
      const warnings = el("healthWarnings");
      warnings.replaceChildren(
        ...(health.warnings || []).map((text) => {
          const item = document.createElement("li");
          item.textContent = text;
          return item;
        }),
      );
      const facts = el("healthFacts");
      facts.replaceChildren();
      const cameras = health.cameras || {};
      fact(facts, "Cameras recording", `${cameras.recording || 0} of ${cameras.enabled || 0} enabled (${cameras.total || 0} total)`);
      const disk = health.disk || {};
      if (disk.total) fact(facts, "Recording storage", `${formatBytes(disk.free)} free of ${formatBytes(disk.total)}`);
      const files = health.data_files || {};
      fact(facts, "Database", `${formatBytes(files["nvr.sqlite3"] || 0)} · audit ${formatBytes(files["audit.sqlite3"] || 0)}`);
      const audit = health.audit || {};
      fact(facts, "Audit log", `${audit.count || 0} entries, kept ${audit.retention_days || "—"} days`);
      const security = health.security || {};
      fact(facts, "Credential key", security.key_source || "—");
      fact(facts, "HTTPS proxy", (security.trusted_proxies || []).length ? security.trusted_proxies.join(", ") : "not configured");
      fact(facts, "Two-factor users", String(security.totp_users || 0));
      fact(facts, "Notifications", health.notifications?.enabled ? "on" : "off");
    } catch (error) {
      el("healthSummary").textContent = error.message;
    }
  }

  // ---------------------------------------------------- integration token
  async function loadIntegration() {
    try {
      const data = await api("/api/settings/integration-token");
      el("integrationToken").value = data.token || "";
      el("integrationRotate").disabled = Boolean(data.managed_by_environment);
      el("integrationHint").textContent = data.managed_by_environment
        ? "Set by NVR_INTEGRATION_TOKEN; change it in the container environment."
        : "Rotating breaks every URL that uses the old token.";
    } catch (error) {
      el("integrationState").textContent = error.message;
    }
  }

  async function rotateIntegration() {
    if (!window.confirm("Create a new integration token? Home Assistant URLs that use the old one stop working.")) return;
    el("integrationState").textContent = "Rotating…";
    try {
      const data = await api("/api/settings/integration-token/rotate", { method: "POST", body: "{}" });
      el("integrationToken").value = data.token;
      state.integrationToken = data.token;
      el("integrationState").textContent = "New token created";
    } catch (error) {
      el("integrationState").textContent = error.message;
    }
  }

  // --------------------------------------------------------- notifications
  const CHANNEL_FIELDS = {
    webhook: [
      { key: "url", label: "URL", type: "url", placeholder: "https://example.com/hook" },
      { key: "secret", label: "Signing secret (optional)", type: "password", secret: true },
    ],
    ntfy: [
      { key: "url", label: "Server", type: "url", placeholder: "https://ntfy.sh/" },
      { key: "topic", label: "Topic", type: "text" },
      { key: "token", label: "Access token (optional)", type: "password", secret: true },
    ],
    telegram: [
      { key: "bot_token", label: "Bot token", type: "password", secret: true },
      { key: "chat_id", label: "Chat ID", type: "text" },
    ],
  };

  function channelCard(channel) {
    const card = document.createElement("fieldset");
    card.className = "notify-channel";
    card.dataset.type = channel.type;
    card.dataset.id = channel.id || "";
    const legend = document.createElement("legend");
    legend.textContent = channel.type;
    card.appendChild(legend);

    const head = document.createElement("div");
    head.className = "notify-channel-head";
    const name = document.createElement("input");
    name.dataset.field = "name";
    name.value = channel.name || channel.type;
    name.setAttribute("aria-label", "Channel name");
    const enabledLabel = document.createElement("label");
    enabledLabel.className = "check-row";
    const enabled = document.createElement("input");
    enabled.type = "checkbox";
    enabled.dataset.field = "enabled";
    enabled.checked = channel.enabled !== false;
    enabledLabel.append(enabled, document.createTextNode(" Enabled"));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "danger";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => card.remove());
    head.append(name, enabledLabel, remove);
    card.appendChild(head);

    CHANNEL_FIELDS[channel.type].forEach((spec) => {
      const label = document.createElement("label");
      label.textContent = spec.label;
      const input = document.createElement("input");
      input.type = spec.type;
      input.dataset.field = spec.key;
      input.autocomplete = "off";
      if (spec.placeholder) input.placeholder = spec.placeholder;
      if (spec.secret) {
        input.dataset.secret = "true";
        input.placeholder = channel[`${spec.key}_set`] ? "Saved — leave blank to keep" : "";
      } else {
        input.value = channel[spec.key] || "";
      }
      label.appendChild(input);
      card.appendChild(label);
    });
    return card;
  }

  function renderNotifications() {
    const settings = notify.settings;
    el("notifyEnabled").checked = Boolean(settings.enabled);
    el("notifyCooldown").value = settings.cooldown_minutes || 10;
    const triggers = el("notifyTriggers");
    triggers.replaceChildren();
    Object.entries(settings.available_triggers || {}).forEach(([key, label]) => {
      const row = document.createElement("label");
      row.className = "check-row";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = key;
      box.checked = Boolean(settings.triggers?.[key]);
      row.append(box, document.createTextNode(` ${label}`));
      triggers.appendChild(row);
    });
    el("notifyChannels").replaceChildren(...(settings.channels || []).map(channelCard));
  }

  async function loadNotifications() {
    try {
      notify.settings = (await api("/api/notifications")).notifications;
      notify.loaded = true;
      renderNotifications();
    } catch (error) {
      el("notifyState").textContent = error.message;
    }
  }

  function notificationPayload() {
    const triggers = {};
    el("notifyTriggers").querySelectorAll("input").forEach((box) => {
      triggers[box.value] = box.checked;
    });
    const channels = [...el("notifyChannels").querySelectorAll(".notify-channel")].map((card) => {
      const channel = { type: card.dataset.type };
      if (card.dataset.id) channel.id = card.dataset.id;
      card.querySelectorAll("[data-field]").forEach((input) => {
        channel[input.dataset.field] = input.type === "checkbox" ? input.checked : input.value.trim();
      });
      return channel;
    });
    return {
      enabled: el("notifyEnabled").checked,
      cooldown_minutes: Number(el("notifyCooldown").value) || 10,
      triggers,
      channels,
    };
  }

  async function saveNotifications(event) {
    event?.preventDefault();
    el("notifyState").textContent = "Saving…";
    try {
      notify.settings = (await api("/api/notifications", {
        method: "PUT",
        body: JSON.stringify(notificationPayload()),
      })).notifications;
      renderNotifications();
      el("notifyState").textContent = "Saved";
      return true;
    } catch (error) {
      el("notifyState").textContent = error.message;
      return false;
    }
  }

  async function testNotifications() {
    if (!(await saveNotifications())) return;
    el("notifyState").textContent = "Sending test…";
    const list = el("notifyResults");
    list.replaceChildren();
    try {
      const { results } = await api("/api/notifications/test", { method: "POST", body: "{}" });
      if (!results.length) {
        const item = document.createElement("li");
        item.textContent = "No enabled channels.";
        list.appendChild(item);
      }
      results.forEach((result) => {
        const item = document.createElement("li");
        item.className = result.ok ? "ok" : "failed";
        item.textContent = `${result.channel}: ${result.ok ? `delivered (${result.status})` : result.error || `HTTP ${result.status}`}`;
        list.appendChild(item);
      });
      el("notifyState").textContent = "Test sent";
    } catch (error) {
      el("notifyState").textContent = error.message;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    el("healthRefresh").addEventListener("click", loadHealth);
    el("integrationShow").addEventListener("click", () => {
      const input = el("integrationToken");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      el("integrationShow").textContent = show ? "Hide" : "Show";
    });
    el("integrationCopy").addEventListener("click", () => copyValue("integrationToken"));
    el("integrationRotate").addEventListener("click", rotateIntegration);
    el("notifyForm").addEventListener("submit", saveNotifications);
    el("notifyTest").addEventListener("click", testNotifications);
    el("notifyAdd").addEventListener("click", () => {
      const type = el("notifyAddType").value;
      el("notifyChannels").appendChild(channelCard({ type, name: type, enabled: true }));
    });
  });

  document.addEventListener("harpia:navigate", (event) => {
    if (!can("manage_settings")) return;
    if (event.detail.page === "dashboard") loadHealth();
    if (event.detail.page === "settings") {
      loadIntegration();
      loadNotifications();
    }
  });
  document.addEventListener("harpia:status", () => {
    if (!can("manage_settings")) return;
    const page = String(window.location.hash || "#dashboard").replace(/^#/, "").split("?")[0] || "dashboard";
    if (page === "dashboard" && !notify.healthLoaded) {
      notify.healthLoaded = true;
      loadHealth();
    }
  });
})();
