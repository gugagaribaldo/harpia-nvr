const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "static", "index.html"), "utf8");
const app = fs.readFileSync(path.join(root, "static", "app.js"), "utf8");
const ui = fs.readFileSync(path.join(root, "static", "ui.js"), "utf8");

function ids(source) {
  return [...source.matchAll(/\bid=["']([^"']+)["']/g)].map((match) => match[1]);
}

test("redesigned shell has distinct primary views", () => {
  const pages = ["dashboard", "live", "cameras", "recordings", "events", "settings"];
  for (const page of pages) {
    assert.match(html, new RegExp(`data-page=["']${page}["']`));
    assert.match(html, new RegExp(`data-page-target=["']${page}["']`));
  }
});

test("web pages use the Harpia icon as favicon", () => {
  const login = fs.readFileSync(path.join(root, "static", "login.html"), "utf8");
  assert.match(html, /rel=["']icon["'][^>]+href=["']\/favicon\.svg["']/);
  assert.match(login, /rel=["']icon["'][^>]+href=["']\/favicon\.svg["']/);
  assert.ok(fs.existsSync(path.join(root, "static", "favicon.svg")));
});

test("web app is installable and kiosk stays in the current window", () => {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(root, "static", "manifest.webmanifest"), "utf8"),
  );
  const worker = fs.readFileSync(path.join(root, "static", "service-worker.js"), "utf8");
  assert.equal(manifest.display, "standalone");
  assert.equal(manifest.start_url, "/");
  assert.match(worker, /serviceWorker|skipWaiting|clients\.claim/);
  assert.match(html, /rel=["']manifest["'][^>]+href=["']\/manifest\.webmanifest["']/);
  assert.match(ui, /setKioskMode\(!kioskMode\)/);
  assert.match(ui, /^  function setKioskMode\(enabled\) \{/m);
  assert.doesNotMatch(ui, /window\.open\(["']\/wall/);
});

test("web shell uses the fixed dark blue steel theme", () => {
  const css = fs.readFileSync(path.join(root, "static", "styles.css"), "utf8");
  assert.match(css, /--bg:\s*#0b1118/);
  assert.match(css, /--accent:\s*#5c8fc2/);
  assert.doesNotMatch(html, /id=["']themeToggle["']/);
  assert.match(html, /dataset\.theme\s*=\s*["']dark["']/);
  assert.match(html, /class=["']brand-mark["'][^>]+src=["']\/favicon\.svg["']/);
});

test("index keeps every DOM id used by the existing app controller", () => {
  const htmlIds = new Set(ids(html));
  const appIds = [
    ...app.matchAll(/\$\(["']([^"']+)["']\)/g),
  ].map((match) => match[1]);

  const missing = [...new Set(appIds)].filter((id) => !htmlIds.has(id));
  assert.deepEqual(missing, []);
});

test("index does not contain duplicate ids", () => {
  const all = ids(html);
  const duplicates = all.filter((id, index) => all.indexOf(id) !== index);
  assert.deepEqual([...new Set(duplicates)], []);
});

test("user management exposes role profiles and access-aware navigation", () => {
  assert.match(html, /id=["']newUserRole["']/);
  for (const role of ["admin", "user", "viewer"]) {
    assert.match(html, new RegExp(`value=["']${role}["']`));
  }
  assert.match(app, /applyAccessProfile/);
  assert.match(app, /\["settings", "cameras"\]\.includes\(page\)/);
  assert.match(ui, /\["settings", "cameras"\]\.includes\(next\)/);
  assert.match(app, /update_user_role|\/api\/users\//);
});

test("camera stream credentials are masked by default", () => {
  assert.match(
    html,
    /<input[^>]+id=["']rtspUrl["'][^>]+type=["']password["']|<input[^>]+type=["']password["'][^>]+id=["']rtspUrl["']/
  );
  assert.match(html, /id=["']toggleRtspVisibility["']/);
});

test("multi-camera live wall and camera picker are present", () => {
  assert.match(html, /id=["']liveWall["']/);
  assert.match(html, /id=["']wallCameraPicker["']/);
  assert.match(html, /id=["']wallLayout["']/);
  assert.match(ui, /Position \$\{index \+ 1\}/);
  assert.match(ui, /Choose a camera for position \$\{index \+ 1\}/);
  assert.match(ui, /next\[slotIndex\] = ["']["']/);
  assert.doesNotMatch(html, /Loading cameras/);
});

test("live wall exposes kiosk, fullscreen, paging, and focus controls", () => {
  for (const id of [
    "wallPreviousPage",
    "wallNextPage",
    "wallRotation",
    "openWallKiosk",
    "wallFullscreen",
    "wallLogout",
    "wallExitFocus",
  ]) {
    assert.match(html, new RegExp(`id=["']${id}["']`));
  }
  for (const layout of ["1x1", "2x2", "3x3", "4x4", "1+5", "1+7"]) {
    assert.match(html, new RegExp(`value=["']${layout.replace("+", "\\+")}["']`));
  }
  assert.match(ui, /requestFullscreen/);
  assert.match(ui, /location\.pathname === ["']\/wall["']/);
  assert.match(ui, /focusedWallCameraId/);
  assert.match(ui, /live-wall-active/);
  assert.match(app, /\$\(["']wallLogout["']\)\.addEventListener\(["']click["'], logout\)/);
});

test("live wall hides native video controls and prioritizes the grid", () => {
  const player = fs.readFileSync(path.join(root, "static", "go2rtc-player.js"), "utf8");
  const css = fs.readFileSync(path.join(root, "static", "styles.css"), "utf8");
  assert.match(player, /closest\(["']\.wall-tile["']\)/);
  assert.match(css, /body\.live-wall-active \.focus-panel/);
  assert.match(css, /body\.live-wall-active \.topbar/);
  assert.match(ui, /data-wall-ptz=["']home["']/);
  assert.match(ui, /data-wall-ptz=["']set_home["']/);
  assert.match(ui, /sendWallPtz/);
  assert.match(ui, /features\.length === 0/);
  assert.match(css, /wall-tile harpia-nvr-live-player > video[\s\S]*object-fit: contain/);
  assert.match(css, /\.wall-tile-header[\s\S]*bottom: 0/);
  assert.match(ui, /fitWallToPanel/);
  assert.match(ui, /16 \/ 9/);
  assert.match(ui, /fitWallVideo/);
  assert.match(ui, /< 0\.005/);
});

test("refresh explicitly restarts live players before reloading status", () => {
  assert.match(app, /window\.plainNvrUi\?\.stopWallPlayers\?\.\(\)/);
  assert.match(app, /if \(restartFocusedPlayer\) stopLiveMedia\(\)/);
  assert.match(app, /addEventListener\(["']click["'], refreshStatus\)/);
});

test("idle but available relays are not mislabeled as recovering", () => {
  assert.match(ui, /relay\?\.available !== true \|\| relay\?\.media_state === ["']stalled["']/);
  assert.match(app, /relay\?\.available === true && relay\?\.media_state !== ["']stalled["']/);
});

test("frontend scripts parse as JavaScript", () => {
  assert.doesNotThrow(() => new vm.Script(app, { filename: "app.js" }));
  assert.doesNotThrow(() => new vm.Script(ui, { filename: "ui.js" }));
});

test("ui controller is loaded after the existing app controller", () => {
  const appIndex = html.indexOf('src="/app.js"');
  const uiIndex = html.indexOf('src="/ui.js"');
  assert.ok(appIndex >= 0);
  assert.ok(uiIndex > appIndex);
});
