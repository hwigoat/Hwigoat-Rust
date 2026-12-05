const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "fixture-probe.js"), "utf8");

function setup(visible = true) {
  const frames = [];
  let listener;
  const document = {
    title: "fixture", pictureInPictureElement: null,
    visibilityState: visible ? "visible" : "hidden",
    addEventListener(name, callback) {
      assert.equal(name, "visibilitychange");
      listener = callback;
    }
  };
  const window = {};
  vm.runInNewContext(source, {
    window, document,
    requestAnimationFrame(callback) { frames.push(callback); }
  });
  return {
    document,
    start: window.hwigoatFixtureProbe,
    visibility(state) { document.visibilityState = state; listener(); },
    frame() { frames.shift()?.(); },
    count() { return frames.length; }
  };
}

test("visible tab needs two animation frames; reports PIP in its document", () => {
  const s = setup();
  s.document.pictureInPictureElement = {};
  s.start(13);
  s.frame();
  assert.equal(s.document.title, "fixture");
  s.frame();
  assert.equal(s.document.title, "HWIGOAT_FIXTURE_FRAME:13:1");
});

test("hidden tab does not schedule until visible and ignores invalid tokens", () => {
  const s = setup(false);
  s.start(19);
  assert.equal(s.count(), 0);
  s.visibility("visible");
  s.start("20");
  s.frame();
  s.frame();
  assert.equal(s.document.title, "HWIGOAT_FIXTURE_FRAME:19:0");
});

test("superseded token never acknowledges and hiding during a frame delays completion", () => {
  const s = setup();
  s.start(1);
  s.start(2);
  s.frame();
  s.frame();
  s.visibility("hidden");
  s.frame();
  s.frame();
  assert.equal(s.document.title, "fixture");
  s.visibility("visible");
  s.frame();
  s.frame();
  assert.equal(s.document.title, "HWIGOAT_FIXTURE_FRAME:2:0");
});
