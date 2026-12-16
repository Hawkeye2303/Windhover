// Windhover trade bridge: the part that runs in the trade page's own context (Manifest V3
// "world": "MAIN", only on https://www.pathofexile.com/trade2/*, before the page's code).
//
// It never sends a request. The page's own fetch() and XMLHttpRequest calls are passed
// through unchanged (the three `.apply(this, arguments)` lines below); only the answers the
// page itself receives from the trade site's search and fetch API are read, after they
// arrived, and handed to the extension (relay.js) with window.postMessage. Nothing on the
// page is clicked, changed or loaded. Cookies are never touched.
//
// What it found out about the page (v0.74.2, the first test: no listings passed on) goes to
// the popup's "What it saw" as words and counts only, never listing data: whether its hooks
// were in place before the page's first API request and whether fetch and XMLHttpRequest
// were still the browser's own then ("ready"); each search and fetch request the page made,
// from the page's own resource timing list, with how it was made ("timing"); and each
// answer the hooks saw, with its HTTP status ("seen"). More "timing" than "seen" means the
// page's calls go around the hooks.
(() => {
  "use strict";
  const TAG = "windhover-trade-bridge/1";
  const ORIGIN = "https://www.pathofexile.com";
  const API = /^\/api\/trade2\/(search|fetch)\//;
  const MAX_TEXT = 2 * 1024 * 1024;
  if (location.origin !== ORIGIN || !location.pathname.startsWith("/trade2/")) return;

  // The address the page was opened with: for "Open this search on the trade site" its
  // ?q= is exactly the search the app wrote (read once, before the page changes it).
  const pageQ = new URLSearchParams(location.search).get("q");
  let pageQPassed = false;

  function note(kind, fields) {
    try {
      window.postMessage(Object.assign({ tag: TAG, kind }, fields), ORIGIN);
    } catch (_) {
      // never disturb the page
    }
  }

  function isNative(f) {
    try {
      return typeof f === "function"
        && /\{\s*\[native code\]\s*\}\s*$/.test(Function.prototype.toString.call(f));
    } catch (_) {
      return false;
    }
  }

  function kindOf(url) {
    let u;
    try {
      u = new URL(url, location.href);
    } catch (_) {
      return null;
    }
    if (u.origin !== ORIGIN) return null;
    const m = API.exec(u.pathname);
    return m ? m[1] : null;
  }

  function pass(kind, url, text, body) {
    try {
      if (typeof text !== "string" || text.length > MAX_TEXT) return;
      const message = { tag: TAG, kind, url: String(url), path: location.pathname, text };
      if (kind === "search") {
        if (typeof body === "string") message.body = body;
        if (pageQ && !pageQPassed) message.pageQ = pageQ;
        pageQPassed = true;
      }
      window.postMessage(message, ORIGIN);
    } catch (_) {
      // never disturb the page
    }
  }

  // the page as this script found it, before it changed anything (sent once the extension's
  // relay surely listens)
  const found = {
    state: String(document.readyState).slice(0, 20),
    before: 0,
    fetchNative: isNative(window.fetch),
    xhrNative: isNative(window.XMLHttpRequest),
    openNative: isNative(window.XMLHttpRequest && XMLHttpRequest.prototype.open),
    sendNative: isNative(window.XMLHttpRequest && XMLHttpRequest.prototype.send),
  };
  try {
    found.before = performance.getEntriesByType("resource")
      .filter((e) => kindOf(e.name)).length;
  } catch (_) {
    // no timing list: left at 0
  }
  document.addEventListener("DOMContentLoaded", () => note("ready", found), { once: true });

  // every search and fetch request the page made, from its own timing list (read only)
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        const kind = kindOf(e.name);
        if (!kind) continue;
        note("timing", { api: kind, initiator: String(e.initiatorType || "").slice(0, 20),
                         status: Number.isInteger(e.responseStatus) ? e.responseStatus : 0 });
      }
    }).observe({ type: "resource", buffered: true });
  } catch (_) {
    // no PerformanceObserver: only the hooks' counts
  }

  const pageFetch = window.fetch;
  if (typeof pageFetch === "function") {
    window.fetch = function (input, init) {
      const answer = pageFetch.apply(this, arguments);   // the page's own call, unchanged
      try {
        const url = input instanceof Request ? input.url : String(input);
        const kind = kindOf(url);
        if (kind) {
          const body = init && typeof init.body === "string" ? init.body : null;
          answer.then((response) => {
            note("seen", { api: kind, how: "fetch", status: response ? response.status : 0,
                           type: "" });
            if (response && response.ok) {
              response.clone().text().then((text) => pass(kind, url, text, body), () => {});
            }
          }, () => {});
        }
      } catch (_) {
        // never disturb the page
      }
      return answer;
    };
  }

  const proto = XMLHttpRequest.prototype;
  const pageOpen = proto.open;
  const pageSend = proto.send;
  const watched = new WeakMap();
  proto.open = function (method, url) {
    try {
      const kind = kindOf(url);
      if (kind) watched.set(this, { kind, url: String(url) });
      else watched.delete(this);
    } catch (_) {
      // never disturb the page
    }
    return pageOpen.apply(this, arguments);   // the page's own call, unchanged
  };
  proto.send = function (body) {
    try {
      const info = watched.get(this);
      if (info) {
        info.body = typeof body === "string" ? body : null;
        this.addEventListener("load", function () {
          try {
            note("seen", { api: info.kind, how: "xhr", status: this.status,
                           type: String(this.responseType).slice(0, 20) });
            if (this.status !== 200) return;
            let text = null;
            if (this.responseType === "" || this.responseType === "text") {
              text = this.responseText;
            } else if (this.responseType === "json") {
              text = JSON.stringify(this.response);
            } else if (this.responseType === "arraybuffer" && this.response) {
              text = new TextDecoder().decode(this.response);
            } else if (this.responseType === "blob" && this.response) {
              this.response.text().then((value) => pass(info.kind, info.url, value, info.body),
                                        () => {});
            }
            if (text !== null) pass(info.kind, info.url, text, info.body);
          } catch (_) {
            // never disturb the page
          }
        });
      }
    } catch (_) {
      // never disturb the page
    }
    return pageSend.apply(this, arguments);   // the page's own call, unchanged
  };
})();
