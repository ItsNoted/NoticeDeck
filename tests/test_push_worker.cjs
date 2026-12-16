const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { runInNewContext } = require("node:vm");

function worker(userAgent = "", fetch = async () => {}) {
  const callbacks = {};
  const shown = [];
  const opened = [];
  let installs = 0;
  const self = {
    location: { origin: "https://notices.test" },
    navigator: { userAgent },
    skipWaiting: async () => { installs++; },
    addEventListener: (name, cb) => { callbacks[name] = cb; },
    registration: { showNotification: async (...args) => { shown.push(args); } },
    clients: {
      matchAll: async () => [],
      openWindow: async (url) => { opened.push(url); },
    },
  };
  runInNewContext(
    readFileSync(path.join(__dirname, "../noticedeck/static/push-worker.js"), "utf8"),
    { self, URL, fetch },
  );
  return { callbacks, shown, opened, installs: () => installs };
}

test("push shows the site title and full alert body, without the deck name", async () => {
  const { callbacks, shown, opened } = worker();
  let task;
  const waitUntil = (promise) => { task = promise; };
  callbacks.push({
    data: { json: () => ({
      title: "Practice moved to the gym at 4. Meet at the west entrance.",
      site_name: "Skyraven High School", deck: "Football", url: "/posts/142",
    }) },
    waitUntil,
  });
  await task;
  assert.equal(shown[0][0], "Skyraven High School");
  assert.equal(shown[0][1].body, "Practice moved to the gym at 4. Meet at the west entrance.");
  assert.equal(shown[0][1].icon, "https://notices.test/pwa-icons/192.png");
  assert.equal(shown[0][1].data.url, "/posts/142");
  callbacks.notificationclick({
    notification: { close: () => {}, data: shown[0][1].data },
    waitUntil,
  });
  await task;
  assert.equal(opened[0], "https://notices.test/posts/142");
});

test("worker ignores unsafe paths and malformed push data", () => {
  const { callbacks, shown, opened } = worker();
  const waitUntil = () => { assert.fail("unexpected notification work"); };
  for (const url of ["https://example.org/posts/2", "//example.org", "/admin", "/posts/test", "/posts/1?x"]) {
    callbacks.push({ data: { json: () => ({ title: "New notice", url }) }, waitUntil });
    callbacks.notificationclick({ notification: { close: () => {}, data: { url } }, waitUntil });
  }
  callbacks.push({ data: { json: () => { throw new Error(); } }, waitUntil });
  assert.equal(shown.length, 0);
  assert.equal(opened.length, 0);
});

test("worker activates the new display and handles older alerts and the admin test", async () => {
  const { callbacks, shown, installs } = worker();
  let task;
  const waitUntil = (promise) => { task = promise; };
  callbacks.install({ waitUntil });
  await task;
  assert.equal(installs(), 1);
  callbacks.push({ data: { json: () => ({ title: "Older alert", url: "/posts/12" }) }, waitUntil });
  await task;
  assert.equal(shown[0][0], "NoticeDeck");
  assert.equal(shown[0][1].body, "Older alert");
  callbacks.push({ data: { json: () => ({ title: "NoticeDeck test", url: "/" }) }, waitUntil });
  await task;
  assert.equal(shown[1][0], "NoticeDeck test");
  assert.equal(shown[1][1].body, "This device can receive NoticeDeck alerts.");
});


test("worker renders branded site icon without trusting notification or deck icon data", async () => {
  const { callbacks, shown } = worker();
  let task;
  callbacks.push({
    data: { json: () => ({
      title: "New notice",
      url: "/posts/21",
      icon: "https://outside.test/private.png",
      deck_icon: "/decks/members/private.svg",
    }) },
    waitUntil: (promise) => { task = promise; },
  });
  await task;
  assert.equal(shown[0][0], "NoticeDeck");
  assert.equal(shown[0][1].body, "New notice");
  assert.equal(shown[0][1].icon, "https://notices.test/pwa-icons/192.png");
  assert.deepEqual(Object.keys(shown[0][1].data), ["url"]);
});


test("Apple push uses a short non-brand title even with a generic worker UA", async () => {
  const { callbacks, shown } = worker("Mozilla/5.0 AppleWebKit/605.1.15");
  let task;
  const waitUntil = (promise) => { task = promise; };
  const send = async (data) => {
    callbacks.push({ data: { json: () => data }, waitUntil });
    await task;
  };
  const notice = "Friday Night Football: Skyravens vs. Timberwolves";
  await send({ title: notice, native_title: true, url: "/posts/21" });
  assert.equal(shown[0][0], "New notice");
  assert.equal(shown[0][1].body, notice);
  assert.equal(shown[0][1].data.url, "/posts/21");

  await send({ title: "NoticeDeck test", url: "/" });
  assert.equal(shown[1][0], "NoticeDeck test");
  assert.equal(shown[1][1].body, "This device can receive NoticeDeck alerts.");
});

test("unflagged payloads keep the configured title", async () => {
  const { callbacks, shown } = worker(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/26.2 Safari/605.1.15"
  );
  let task;
  callbacks.push({
    data: { json: () => ({ title: "Practice at 4", site_name: "Skyraven High School", url: "/posts/3" }) },
    waitUntil: (promise) => { task = promise; },
  });
  await task;
  assert.equal(shown[0][0], "Skyraven High School");
  assert.equal(shown[0][1].body, "Practice at 4");
});

test("records reported taps by POST without cookies, then still opens the notice", async () => {
  const submitted = [];
  const { callbacks, shown, opened } = worker("", async (...args) => {
    submitted.push(args);
    throw new Error("fixture offline");
  });
  let task;
  const waitUntil = promise => { task = promise; };
  const token = "12.1999999999." + "a".repeat(32) + "." + "b".repeat(64);
  callbacks.push({ data: { json: () => ({ title: "New notice", url: "/posts/12", tap: token }) }, waitUntil });
  await task;
  assert.equal(shown[0][1].data.tap, token);
  callbacks.notificationclick({ notification: { close(){}, data: shown[0][1].data }, waitUntil });
  await task;
  assert.deepEqual(opened, ["https://notices.test/posts/12"]);
  assert.equal(submitted.length, 1);
  const [url, opts] = submitted[0];
  assert.equal(url, "/push/tap");
  assert.equal(opts.method, "POST");
  assert.equal(opts.credentials, "omit");
  assert.equal(opts.redirect, "error");
  assert.equal(JSON.parse(opts.body).token, token);
  callbacks.notificationclick({ notification: { close(){}, data: { url: "/", tap: token } }, waitUntil });
  await task;
  assert.equal(submitted.length, 1);
});
