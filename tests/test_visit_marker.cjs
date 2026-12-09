const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const js = fs.readFileSync(path.join(__dirname, "../noticedeck/static/visit-marker.js"), "utf8");
const start = Date.parse("2026-01-20T12:00:00Z");
const minute = 60_000;

function storage() {
  const values = new Map();
  return {
    values,
    getItem(key) { return values.get(key) ?? null; },
    setItem(key, value) { values.set(key, value); },
  };
}

function run({
  now = start, local = storage(), session = storage(), posts = [], pathname = "/",
  previewSeconds, storageDenied = false, hasFeed = true,
} = {}) {
  let marker = null;
  const events = {};
  const cards = posts.map(({ time, pinned = false }) => ({
    pinned,
    querySelector(selector) {
      assert.equal(selector, "time[datetime]");
      return { dateTime: typeof time === "number" ? new Date(time).toISOString() : time };
    },
    before(node) {
      marker = { before: time, content: node.textContent, className: node.className };
    },
  }));
  const feed = {
    dataset: { previewCutoffSeconds: previewSeconds },
    querySelector(selector) {
      assert.equal(selector, ".visit-marker");
      return marker ? { remove() { marker = null; } } : null;
    },
    querySelectorAll(selector) {
      assert.equal(selector, "article[data-visit-post]");
      return cards.filter(({ pinned }) => !pinned);
    },
  };
  const document = {
    querySelector(selector) {
      assert.equal(selector, "[data-visit-feed]");
      return hasFeed ? feed : null;
    },
    createElement(tag) {
      assert.equal(tag, "p");
      return {};
    },
  };
  const window = {
    location: { pathname },
    get localStorage() {
      if (storageDenied) throw new Error("Storage blocked");
      return local;
    },
    sessionStorage: session,
    addEventListener(type, handler) { events[type] = handler; },
  };
  class StubDate extends Date { static now() { return now; } }
  vm.runInNewContext(js, { window, document, Date: StubDate });
  return { local, session, marker, events };
}

test("first visit and refresh do not show a marker", () => {
  const { local, session, marker } = run({ posts: [{ time: start - minute }] });
  assert.equal(marker, null);
  assert.equal(run({
    local, session, now: start + minute,
    posts: [{ time: start + minute / 2 }, { time: start - minute }],
  }).marker, null);
});

test("a later visit puts the marker directly before the first old ordinary post", () => {
  const { local, session } = run();
  const newPosts = [
    { time: start - 10 * minute, pinned: true },
    { time: start + 20 * minute },
    { time: start + minute },
    { time: start },
    { time: start - 10 * minute },
  ];
  const later = run({ local, session, now: start + 31 * minute, posts: newPosts });
  assert.deepEqual(later.marker, {
    before: start, className: "visit-marker", content: "New since your last visit",
  });
  assert.deepEqual(
    run({ local, session, now: start + 34 * minute, posts: newPosts }).marker,
    later.marker,
  );
});

test("only newer, only older, pinned-only, and wrong ordering do not add a divider", () => {
  for (const posts of [
    [{ time: start + minute }],
    [{ time: start - minute }],
    [{ time: start + minute, pinned: true }, { time: start - minute }],
    [{ time: start - minute }, { time: start + minute }],
  ]) {
    const { local } = run();
    assert.equal(run({ local, now: start + 31 * minute, posts }).marker, null);
  }
});

test("invalid feed dates, invalid stored timestamps, and storage errors fail quietly", () => {
  const { local } = run();
  assert.equal(run({ local, now: start + 31 * minute, posts: [
    { time: start + minute }, { time: "garbage" },
  ] }).marker, null);
  const key = [...local.values.keys()][0];
  local.setItem(key, "unparseable");
  assert.equal(run({ local, now: start + 31 * minute, posts: [
    { time: start + minute }, { time: start - minute },
  ] }).marker, null);
  assert.equal(run({ storageDenied: true }).marker, null);
});

test("different site paths are isolated and directory/index paths share visits", () => {
  const { local } = run({ pathname: "/board/" });
  const posts = [{ time: start + minute }, { time: start - minute }];
  assert.equal(run({ local, pathname: "/other/", now: start + 31 * minute, posts }).marker, null);
  assert.equal(run({
    local, pathname: "/board/index.html", now: start + 31 * minute, posts,
  }).marker.before, start - minute);
});

test("the preview markup activates the sample divider without persisting it", () => {
  const { local, session, marker } = run({
    previewSeconds: "3600",
    posts: [{ time: start - minute }, { time: start - 61 * minute }],
  });
  assert.equal(marker.before, start - 61 * minute);
  assert.equal(local.values.size, 0);
  assert.equal(session.values.size, 0);
});

test("a non-feed page does not touch storage", () => {
  const { local, session } = run({ hasFeed: false });
  assert.equal(local.values.size, 0);
  assert.equal(session.values.size, 0);
});
