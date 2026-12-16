// Windhover trade bridge: the extension's content script (its own isolated context, only on
// https://www.pathofexile.com/trade2/*). It takes what page.js read from the page's own
// answers and hands it to the extension's service worker (background.js). It reads nothing
// else of the page and sends no request.
(() => {
  "use strict";
  const TAG = "windhover-trade-bridge/1";
  const ORIGIN = "https://www.pathofexile.com";
  const MAX_TEXT = 2 * 1024 * 1024;
  const MAX_SMALL = 65536;

  // This tab's port to the service worker (v0.74.3): open while the page is, so the
  // extension knows a trade tab is open (its icon in colour, the connection to Windhover
  // open). It closes by itself when the page closes or leaves; it is opened again when the
  // browser restarted the service worker, or when the page comes back from the back/forward
  // cache.
  let tabPort = null;
  let opened = 0;
  function openTabPort() {
    if (tabPort) return;
    try {
      tabPort = chrome.runtime.connect({ name: "trade-tab" });
    } catch (_) {
      return;   // the extension was reloaded: this page's copy of the script is orphaned
    }
    opened = Date.now();
    tabPort.onDisconnect.addListener(() => {
      tabPort = null;
      // The service worker restarted (it had held the port a while): connect again, once.
      // A refusal comes at once and is not retried.
      if (Date.now() - opened > 5000) {
        setTimeout(openTabPort, 1000);
      }
    });
  }
  openTabPort();
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) openTabPort();
  });
  window.addEventListener("pagehide", () => {
    if (tabPort) {
      const p = tabPort;
      tabPort = null;
      p.disconnect();
    }
  });

  window.addEventListener("message", (event) => {
    if (event.source !== window || event.origin !== ORIGIN) return;
    const m = event.data;
    if (!m || typeof m !== "object" || m.tag !== TAG) return;
    if (m.kind === "ready" || m.kind === "timing" || m.kind === "seen") {
      const diag = notes(m);
      if (diag) send({ tag: TAG, kind: "diag", diag });
      return;
    }
    if (m.kind !== "search" && m.kind !== "fetch") return;
    if (typeof m.text !== "string" || m.text.length > MAX_TEXT) return;
    if (typeof m.url !== "string" || m.url.length > 8192) return;
    if (typeof m.path !== "string" || m.path.length > 2048) return;
    const out = { tag: TAG, kind: m.kind, url: m.url, path: m.path, text: m.text };
    if (typeof m.body === "string" && m.body.length <= MAX_SMALL) out.body = m.body;
    if (typeof m.pageQ === "string" && m.pageQ.length <= MAX_SMALL) out.pageQ = m.pageQ;
    send(out);
  });

  function send(out) {
    try {
      chrome.runtime.sendMessage(out).catch(() => {});
    } catch (_) {
      // the extension was reloaded: this page's copy of the script is orphaned
    }
  }

  // The popup's "What it saw" (v0.74.2): only these fields, words and counts, never data.
  function word(value, allowed) {
    return typeof value === "string" && allowed.test(value) ? value : null;
  }

  function count(value) {
    return Number.isInteger(value) && value >= 0 && value < 100000 ? value : 0;
  }

  function notes(m) {
    if (m.kind === "ready") {
      return { kind: "ready", state: word(m.state, /^[a-z]{1,20}$/) || "?",
               before: count(m.before), fetchNative: m.fetchNative === true,
               xhrNative: m.xhrNative === true, openNative: m.openNative === true,
               sendNative: m.sendNative === true };
    }
    const api = word(m.api, /^(search|fetch)$/);
    if (!api) return null;
    if (m.kind === "timing") {
      return { kind: "timing", api, how: word(m.initiator, /^[a-z]{1,20}$/) || "other",
               status: count(m.status) };
    }
    return { kind: "seen", api, how: word(m.how, /^(fetch|xhr)$/) || "other",
             status: count(m.status), type: word(m.type, /^[a-z]{0,20}$/) || "" };
  }
})();
