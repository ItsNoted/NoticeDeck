/* Explicit, browser-local opt in. */
(() => {
  const panel = document.querySelector("[data-push-preferences]");
  const test = document.querySelector("[data-push-test]");
  if (!panel && !test) return;
  const status = document.querySelector("[data-push-status]");
  const localKey = "noticedeck-push-browser-v1";
  const show = (text) => { status.textContent = text; };
  function encode(bytes) {
    return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
  }
  function getOwner(create = false) {
    let owner = localStorage.getItem(localKey);
    if (!owner && create) {
      owner = encode(crypto.getRandomValues(new Uint8Array(32)));
      localStorage.setItem(localKey, owner);
    }
    return owner;
  }
  async function api(path, data) {
    const response = await fetch(path, data ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
    } : {});
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Couldn't save browser alerts.");
    return result;
  }
  if (test) test.addEventListener("click", async () => {
    test.disabled = true;
    try {
      const owner = getOwner();
      if (!owner) throw new Error("Subscribe to a deck on this device first.");
      await api("/admin/push/test", { owner, csrf: test.dataset.csrf });
      show("The push service accepted the test. Check this device for an alert.");
    } catch (error) {
      show(error.message);
    } finally {
      test.disabled = false;
    }
  });
  if (!panel) return;
  const list = panel.querySelector("fieldset");
  const button = panel.querySelector("button");
  let key;
  let worker;
  const supported = window.isSecureContext && "serviceWorker" in navigator &&
    "PushManager" in window && "Notification" in window;
  if (!supported) {
    show("Use a supported browser over HTTPS. On iPhone or iPad, add the board to your Home Screen and open it from there.");
    return;
  }
  async function load() {
    const config = await api("/push/config");
    key = config.key;
    const owner = getOwner();
    if (!config.enabled && !owner) {
      show("Phone alerts are not enabled for this board.");
      return;
    }
    if (config.enabled) {
      // Registration grants no notification permission. Prepare it before the click.
      await navigator.serviceWorker.register("/sw.js");
      worker = await navigator.serviceWorker.ready;
    }
    const selected = owner ? (await api("/push/preferences", { owner })).decks : [];
    for (const deck of config.decks) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = String(deck.id);
      input.checked = config.enabled && selected.includes(deck.id);
      input.disabled = !config.enabled;
      label.append(input, document.createTextNode(" " + deck.name));
      list.append(label);
    }
    list.hidden = false;
    button.hidden = false;
    show(config.enabled ? "Choose the decks that can send alerts to this device." : "Delivery is paused. You can still remove this browser.");
  }
  button.addEventListener("click", async () => {
    const decks = Array.from(list.querySelectorAll("input:checked"), (input) => Number(input.value));
    button.disabled = true;
    try {
      if (decks.length === 0) {
        const owner = getOwner();
        if (owner) await api("/push/preferences", { owner, decks });
        const registration = await navigator.serviceWorker.getRegistration("/");
        const existing = await registration?.pushManager.getSubscription();
        if (existing) await existing.unsubscribe();
        if (owner) localStorage.removeItem(localKey);
        show("This browser won’t get phone alerts.");
        return;
      }
      if (!key) throw new Error("Phone alerts are not enabled for this board.");
      // Request permission before awaiting browser/network work so it stays tied to this click.
      if (await Notification.requestPermission() !== "granted") {
        throw new Error("Phone alerts were not allowed. Check this browser's notification settings.");
      }
      const owner = getOwner(true);
      const bytes = Uint8Array.from(atob(key.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
      let sub = await worker.pushManager.getSubscription();
      if (sub && sub.options?.applicationServerKey && encode(new Uint8Array(sub.options.applicationServerKey)) !== key) {
        await sub.unsubscribe();
        sub = null;
      }
      if (!sub) sub = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
      await api("/push/preferences", { owner, decks, subscription: sub.toJSON() });
      show("Phone alerts saved for this device.");
    } catch (error) {
      show(error.message || "This browser couldn't save alerts.");
    } finally {
      button.disabled = false;
    }
  });
  load().catch(() => show("Couldn't load phone alerts. Reload the page and try again."));
})();
