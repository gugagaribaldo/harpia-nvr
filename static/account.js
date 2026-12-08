// "My account" page: change own password and manage two-factor sign-in.
(function () {
  const el = (id) => document.getElementById(id);
  const account = { totpEnabled: false };

  function renderTotp() {
    const on = account.totpEnabled;
    el("totpState").textContent = on ? "On" : "Off";
    el("totpState").className = `chip ${on ? "ok" : "warn"}`;
    el("totpOff").hidden = on || !el("totpEnroll").hidden;
    el("totpDisable").hidden = !on;
  }

  async function loadAccount() {
    try {
      const data = await api("/api/auth/state");
      account.totpEnabled = Boolean(data.totp_enabled);
      el("accountSummary").textContent = `Signed in as ${data.username || state.username} (${data.role || state.role}).`;
    } catch (error) {
      el("totpMessage").textContent = error.message;
    }
    renderTotp();
  }

  async function changePassword(event) {
    event.preventDefault();
    const next = el("accountNewPassword").value;
    if (next !== el("accountRepeatPassword").value) {
      el("passwordState").textContent = "The new passwords do not match.";
      return;
    }
    el("passwordState").textContent = "Saving…";
    try {
      const result = await api("/api/auth/password", {
        method: "POST",
        body: JSON.stringify({ current_password: el("currentPassword").value, new_password: next }),
      });
      event.target.reset();
      const others = result.sessions_revoked || 0;
      el("passwordState").textContent = `Password changed${others ? `; ${others} other session(s) signed out` : ""}`;
    } catch (error) {
      el("passwordState").textContent = error.message;
    }
  }

  async function startSetup() {
    el("totpMessage").textContent = "";
    try {
      const data = await api("/api/auth/totp/setup", { method: "POST", body: "{}" });
      el("totpSecret").value = data.secret.replace(/(.{4})/g, "$1 ").trim();
      el("totpUri").value = data.uri;
      el("totpOpen").href = data.uri;
      el("totpEnroll").hidden = false;
      el("totpOff").hidden = true;
      el("totpEnrollCode").value = "";
      el("totpEnrollCode").focus();
    } catch (error) {
      el("totpMessage").textContent = error.message;
    }
  }

  async function enable(event) {
    event.preventDefault();
    try {
      await api("/api/auth/totp/enable", {
        method: "POST",
        body: JSON.stringify({ code: el("totpEnrollCode").value.trim() }),
      });
      el("totpEnroll").hidden = true;
      el("totpSecret").value = "";
      el("totpUri").value = "";
      account.totpEnabled = true;
      el("totpMessage").textContent = "Two-factor sign-in is on. You will be asked for a code at your next sign-in.";
      renderTotp();
    } catch (error) {
      el("totpMessage").textContent = error.message;
    }
  }

  async function disable(event) {
    event.preventDefault();
    try {
      await api("/api/auth/totp/disable", {
        method: "POST",
        body: JSON.stringify({
          password: el("totpDisablePassword").value,
          code: el("totpDisableCode").value.trim(),
        }),
      });
      event.target.reset();
      account.totpEnabled = false;
      el("totpMessage").textContent = "Two-factor sign-in is off.";
      renderTotp();
    } catch (error) {
      el("totpMessage").textContent = error.message;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    el("passwordForm").addEventListener("submit", changePassword);
    el("totpSetup").addEventListener("click", startSetup);
    el("totpEnroll").addEventListener("submit", enable);
    el("totpDisable").addEventListener("submit", disable);
    el("totpCancel").addEventListener("click", () => {
      el("totpEnroll").hidden = true;
      el("totpSecret").value = "";
      el("totpUri").value = "";
      renderTotp();
    });
    // The otpauth: link is set after setup; keep the SPA router away from it.
    el("totpOpen").addEventListener("click", (event) => {
      if (!el("totpUri").value) event.preventDefault();
      event.stopPropagation();
    });
  });

  document.addEventListener("harpia:navigate", (event) => {
    if (event.detail.page === "account") loadAccount();
  });
})();
