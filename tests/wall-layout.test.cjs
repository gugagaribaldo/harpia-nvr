const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function loadUi() {
  const context = vm.createContext({
    console,
    setInterval: () => 1,
    clearInterval() {},
    performance: { now: () => 0 },
    window: { location: { pathname: "/", hash: "", search: "" } },
    document: {
      addEventListener() {},
      hidden: false,
    },
  });
  context.window.window = context.window;
  vm.runInContext(
    fs.readFileSync(path.join(__dirname, "../static/ui.js"), "utf8"),
    context,
  );
  return context.window.harpiaNvrUi;
}

test("wall layouts reserve the expected number of cells", () => {
  const ui = loadUi();
  assert.equal(ui.wallLayouts["1x1"].tiles.length, 1);
  assert.equal(ui.wallLayouts["2x2"].tiles.length, 4);
  assert.equal(ui.wallLayouts["3x3"].tiles.length, 9);
  assert.equal(ui.wallLayouts["4x4"].tiles.length, 16);
  assert.equal(ui.wallLayouts["1+5"].tiles.length, 6);
  assert.equal(ui.wallLayouts["1+7"].tiles.length, 8);
});

test("wall pages wrap and preserve camera order", () => {
  const ui = loadUi();
  const cameras = ["a", "b", "c", "d", "e", "f", "g"];
  assert.deepEqual(Array.from(ui.wallPageSlice(cameras, 0, 4)), ["a", "b", "c", "d"]);
  assert.deepEqual(Array.from(ui.wallPageSlice(cameras, 1, 4)), ["e", "f", "g"]);
  assert.deepEqual(Array.from(ui.wallPageSlice(cameras, 2, 4)), ["a", "b", "c", "d"]);
});
