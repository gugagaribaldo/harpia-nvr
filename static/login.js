(() => {
  const form = document.getElementById("authForm");
  const username = document.getElementById("username");
  const password = document.getElementById("password");
  const codeField = document.getElementById("codeField");
  const code = document.getElementById("code");
  const credentialFields = document.getElementById("credentialFields");
  const button = document.getElementById("authButton");
  const backButton = document.getElementById("authBack");
  const lead = document.getElementById("authLead");
  const message = document.getElementById("authMessage");
  let setupRequired = false;
  let challenge = "";

  async function request(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...options,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.error || `Request failed: ${response.status}`);
      error.data = data;
      throw error;
    }
    return data;
  }

  function showPasswordStep() {
    challenge = "";
    credentialFields.hidden = false;
    codeField.hidden = true;
    backButton.hidden = true;
    code.required = false;
    username.required = true;
    password.required = true;
    lead.textContent = setupRequired
      ? "Create the local administrator account for this NVR."
      : "Sign in to monitor cameras and recordings.";
    button.textContent = setupRequired ? "Create account" : "Sign in";
    password.value = "";
    password.focus();
  }

  function showCodeStep() {
    credentialFields.hidden = true;
    codeField.hidden = false;
    backButton.hidden = false;
    username.required = false;
    password.required = false;
    code.required = true;
    code.value = "";
    lead.textContent = "Enter the 6-digit code from your authenticator app.";
    button.textContent = "Verify";
    code.focus();
  }

  async function init() {
    const state = await request("/api/auth/state");
    if (state.authenticated) {
      window.location.href = "/";
      return;
    }
    setupRequired = state.setup_required;
    if (setupRequired) {
      password.autocomplete = "new-password";
    }
    username.value = state.username || (setupRequired ? "admin" : "");
    showPasswordStep();
    if (!setupRequired) username.focus();
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    message.textContent = "";
    button.disabled = true;
    try {
      if (challenge) {
        await request("/api/auth/totp", {
          method: "POST",
          body: JSON.stringify({ challenge, code: code.value.trim() }),
        });
        window.location.href = "/";
        return;
      }
      const result = await request(setupRequired ? "/api/auth/setup" : "/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: username.value.trim(),
          password: password.value,
        }),
      });
      if (result.totp_required) {
        challenge = result.challenge;
        showCodeStep();
        button.disabled = false;
        return;
      }
      window.location.href = "/";
    } catch (error) {
      message.textContent = error.message;
      if (challenge && /expired/i.test(error.message)) showPasswordStep();
      button.disabled = false;
    }
  });

  backButton.addEventListener("click", () => {
    message.textContent = "";
    showPasswordStep();
  });

  init().catch((error) => {
    message.textContent = error.message;
  });
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/service-worker.js").catch(() => {});
  }
})();
