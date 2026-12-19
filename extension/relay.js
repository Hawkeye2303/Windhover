// Windhover trade bridge: the extension's content script (its own isolated context, only on
// https://www.pathofexile.com/trade2/*). It takes what page.js read from the page's own
// answers and hands it to the extension's service worker (background.js). It sends no
// request.
//
// Listings only when Windhover asked (feature/trade-site-compare): Windhover opens a search
// with a one-time marker in the address's fragment ("#windhover-ask=<marker>"; a browser
// never sends a fragment to the site). The marker is read once here, when the page starts;
// it takes the page's first search, and only that search's answers (its fetches: the site's
// "Load more" included) go on to the extension, with the marker. Any other page, or another
// search on this one, passes nothing: only a count goes to "What it saw".
//
// The buttons (buttons.js, loaded just before this file): this script keeps the listings of
// the page's own fetch answers in memory, and a click on a row's Compare or Copy for PoB
// sends that one entry to the service worker. Whether the buttons show is the service
// worker's word (the popup's second switch), told over this tab's port.
(() => {
  "use strict";
  const TAG = "windhover-trade-bridge/1";
  const ORIGIN = "https://www.pathofexile.com";
  const MAX_TEXT = 2 * 1024 * 1024;
  const MARKER_KEY = "windhover-ask";   // clean.js FORMAT.marker_key (a test compares)
  const MARKER = /^[A-Za-z0-9_-]{16,64}$/;   // clean.js validMarker

  function markerOf(hash) {
    const parts = String(hash || "").replace(/^#/, "").split("&");
    for (const part of parts) {
      const at = part.indexOf("=");
      if (at > 0 && part.slice(0, at) === MARKER_KEY && MARKER.test(part.slice(at + 1))) {
        return part.slice(at + 1);
      }
    }
    return null;
  }
  const marker = markerOf(location.hash);   // once, before the page can change the address
  let asked = null;   // the search id the marker took: the page's first search

  // The search id a fetch belongs to (its ?query=), or null.
  function searchIdOf(url) {
    const m = /[?&]query=([^&#]*)/.exec(String(url));
    if (!m) return null;
    try {
      return decodeURIComponent(m[1]);
    } catch (_) {
      return null;
    }
  }

  function parsed(text) {
    try {
      return JSON.parse(text);
    } catch (_) {
      return null;
    }
  }

  // The buttons (buttons.js, the popup's second switch): the listings of the page's own
  // fetch answers, kept in this page's memory only, so a row's buttons can send its entry
  // (never read from the markup). Every page's, asked for or not: a button does nothing
  // until it is clicked. Not on live searches, which are left alone.
  const MAX_ENTRIES = 300;
  const entries = new Map();   // listing id -> the page's JSON entry
  function answered(kind, data) {
    if (kind !== "fetch" || !data || !Array.isArray(data.result) || live()) return;
    for (const entry of data.result) {
      if (!entry || typeof entry !== "object" || typeof entry.id !== "string") continue;
      entries.delete(entry.id);
      entries.set(entry.id, entry);
      if (entries.size > MAX_ENTRIES) entries.delete(entries.keys().next().value);
    }
    if (buttons) buttons.refresh();
  }

  function live() {
    return /\/live\/?$/.test(location.pathname);   // clean.js isLivePath
  }

  // A click on one of a row's buttons: that one entry goes to the service worker, which
  // passes it to Windhover and answers with the line shown beside the buttons.
  function click(action, id) {
    const entry = entries.get(id);
    if (!entry || live()) return Promise.resolve({ ok: false, text: "Not on this page" });
    return chrome.runtime.sendMessage({ tag: TAG, kind: "click", action, entry });
  }

  const buttons = typeof windhoverButtons === "object" && windhoverButtons
    ? windhoverButtons.start((id) => entries.get(id) || null, click)   // buttons.js
    : null;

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
    // The service worker says whether the buttons are on (the popup's second switch), when
    // this port opens and whenever the switch changes.
    tabPort.onMessage.addListener((m) => {
      if (m && typeof m === "object" && typeof m.buttons === "boolean" && buttons) {
        buttons.setOn(m.buttons);
      }
    });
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
    const data = parsed(m.text);
    answered(m.kind, data);
    const out = { tag: TAG, kind: m.kind, url: m.url, path: m.path, text: m.text, marker };
    if (m.kind === "search") {
      const id = data && typeof data.id === "string" ? data.id : null;
      if (marker && id && (asked === null || asked === id)) {
        asked = id;
        send(out);
      } else {
        send({ tag: TAG, kind: "unasked", what: "search", seen: 0 });
      }
      return;
    }
    if (marker && asked !== null && searchIdOf(m.url) === asked) {
      send(out);
    } else {
      const seen = data && Array.isArray(data.result) ? data.result.length : 0;
      send({ tag: TAG, kind: "unasked", what: "fetch", seen: Math.min(seen, 1000) });
    }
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
