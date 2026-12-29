// Windhover trade bridge: the service worker. It receives what relay.js passed on from the
// trade page, keeps only the strict format (clean.js) and gives it to the Windhover app on
// this PC through Chrome's native messaging (the small host program the app installs,
// which forwards it over the app's local pipe). No network, no request, no cookies.
//
// State (on or off, the status, how many listings were passed on) lives in
// chrome.storage.session: in memory, gone when the browser closes. Nothing is written to
// disk. The switch is on again after a browser restart.
//
// Active only on the PoE2 trade site's search pages (v0.74.3): each such tab's relay.js
// opens a port ("trade-tab") when its page loads, and the port closes when the page closes
// or leaves the site. The connection to Windhover is opened when the first trade tab
// connects and closed when the last one goes (the helper process then ends). The toolbar
// icon is grey everywhere (the manifest's default) and in colour only on a trade tab.
//
// Two switches (feature/trade-site-compare): "Allow Windhover to read listings when it asks"
// (state.on: the answers of a search Windhover opened with a marker go on) and "Show Compare
// and Copy buttons on trade listings" (state.buttons, on by default: buttons.js on every
// trade search page; a click sends only that listing). Each click waits for the helper's
// answer to it (every message gets exactly one, in order) and is answered with the line the
// page shows beside the buttons.
import { FORMAT, buildClick, buildDropped, buildListings, buildSearch, isLivePath, leagueOf,
  validMarker } from "./clean.js";

const TAG = "windhover-trade-bridge/1";
const PAGE_START = FORMAT.origin + FORMAT.page_prefix;
const ICON_ON = { 16: "icons/icon-16.png", 24: "icons/icon-24.png", 32: "icons/icon-32.png", 48: "icons/icon-48.png", 128: "icons/icon-128.png" };
const ICON_OFF = { 16: "icons/icon-grey-16.png", 24: "icons/icon-grey-24.png", 32: "icons/icon-grey-32.png", 48: "icons/icon-grey-48.png", 128: "icons/icon-grey-128.png" };
const ELSEWHERE = "Active only on the Path of Exile 2 trade site";
const tradeTabs = new Map();   // tab id -> its relay's port, while its trade page is open

const state = { on: true, buttons: true, status: "unknown", passed: 0, dropped: 0,
                diag: newDiag() };

// The lines a click's answer shows beside the buttons.
const CLICK_TEXT = {
  compare: "Sent to Windhover",
  copy: "Sent to Windhover: paste it into PoB",
  appClosed: "Windhover isn't running",
  notInstalled: "Not installed in Windhover (Settings → Browser extension)",
  hostError: "The connection to Windhover failed",
  refused: "Windhover didn't take it",
  off: "The buttons are switched off",
  live: "Not on live searches",
};

// "What it saw" in the popup (v0.74.2): counts and reason codes only, never listing data,
// so a test can tell where listings stop: the page's own requests (timing), the hooks' view
// of the answers (seen), the listings seen and passed on, what was left out and why
// (dropped, by FORMAT.drop_reasons code; last: the latest answer), what went to the helper
// and what it dropped (helperReasons, messages.HOST_REASONS codes).
function newDiag() {
  return { pages: 0, page: null, timing: {}, seen: {}, built: {}, listingsSeen: 0,
           listingsPassed: 0, dropped: {}, last: null, sent: 0, accepted: 0,
           helperDropped: 0, helperReasons: {}, lastError: "" };
}

function tally(group, key) {
  const d = state.diag;
  d[group][key] = (d[group][key] || 0) + 1;
}
const ready = chrome.storage.session.get("state").then((saved) => {
  if (saved && saved.state) Object.assign(state, saved.state);
  if (typeof state.buttons !== "boolean") state.buttons = true;
  if (!state.diag || typeof state.diag !== "object") state.diag = newDiag();
  badge();
});

let port = null;

function save() {
  chrome.storage.session.set({ state });
  badge();
}

// The badge and title, on the trade tabs only; every other tab keeps the grey default.
function badge() {
  const colours = { connected: "#2e7d32", appClosed: "#b26a00", notInstalled: "#b00020",
                    hostError: "#b00020", unknown: "#616161" };
  let text = "";
  let colour = colours[state.status] || colours.unknown;
  if (!state.on && !state.buttons) {
    text = "off";
    colour = colours.unknown;
  } else if (state.status === "connected") {
    text = state.passed > 999 ? "999+" : state.passed > 0 ? String(state.passed) : "";
  } else if (state.status !== "unknown") {
    text = "!";
  }
  for (const tabId of tradeTabs.keys()) {
    quiet(chrome.action.setBadgeText({ tabId, text }));
    quiet(chrome.action.setBadgeBackgroundColor({ tabId, color: colour }));
    quiet(chrome.action.setTitle({ tabId, title: "Windhover trade bridge: " + describe() }));
  }
}

// A tab may close between the check and the call: that's fine.
function quiet(promise) {
  if (promise && typeof promise.catch === "function") promise.catch(() => {});
}

function tabOn(tabId) {
  quiet(chrome.action.setIcon({ tabId, path: ICON_ON }));
  badge();
}

function tabOff(tabId) {
  quiet(chrome.action.setIcon({ tabId, path: ICON_OFF }));
  quiet(chrome.action.setBadgeText({ tabId, text: "" }));
  quiet(chrome.action.setTitle({ tabId, title: "Windhover trade bridge: " + ELSEWHERE }));
}

// "; last answer: 10 seen, 0 passed on: too deep (10)" when the latest answer lost
// listings, so the status line never says only 0 (v0.74.2).
function lastLoss() {
  const a = state.diag && state.diag.last;
  if (!a || a.what !== "fetch" || a.passed >= a.seen || !Object.keys(a.reasons).length) {
    return "";
  }
  const reasons = Object.keys(a.reasons)
    .map((k) => `${FORMAT.drop_reasons[k] || k} (${a.reasons[k]})`).join(", ");
  return `; last answer: ${a.seen} seen, ${a.passed} passed on: ${reasons}`;
}

function describe() {
  if (!state.on && !state.buttons) return "switched off";
  const passed = `${state.passed} listing${state.passed === 1 ? "" : "s"} passed on`;
  const text = {
    connected: state.on ? `connected; ${passed}` : "connected; reading listings is off",
    appClosed: "Windhover isn't running",
    notInstalled: "not installed in Windhover (Settings → Browser extension → Install)",
    hostError: "the connection to Windhover failed",
    unknown: "waiting for a trade search",
  }[state.status] || "";
  return text + (state.on ? lastLoss() : "");
}

// One entry per message sent to the helper, in order: a click's answer function, or null.
// The helper answers every message once, in order; a closed connection answers the rest.
const pending = [];

function flush() {
  const text = CLICK_TEXT[state.status] || CLICK_TEXT.hostError;
  while (pending.length) {
    const answer = pending.shift();
    if (answer) answer({ ok: false, text });
  }
}

function closePort() {
  flush();
  if (port) {
    const p = port;
    port = null;
    try {
      p.disconnect();
    } catch (_) {
      // already gone
    }
  }
}

function connect() {
  if (port) return port;
  if (!tradeTabs.size) return null;   // no trade tab open: no connection to Windhover
  try {
    port = chrome.runtime.connectNative(FORMAT.host);
  } catch (_) {
    port = null;
    state.status = "notInstalled";
    save();
    return null;
  }
  const p = port;
  p.onMessage.addListener(onHostMessage);
  p.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError || p.error;   // Firefox tells it on the port
    if (port !== p) return;
    port = null;
    if (error) {
      state.status = /not found|forbidden|no such native/i.test(error.message || "") ? "notInstalled"
        : "hostError";
      state.diag.lastError = String(error.message || "").slice(0, 200);
      save();
    }
    flush();
  });
  return p;
}

// `answer`: a click's answer function, called with the helper's answer to this message.
function send(message, answer = null) {
  const p = connect();
  if (!p) return false;
  try {
    p.postMessage(message);
  } catch (error) {
    state.status = "hostError";
    state.diag.lastError = String((error && error.message) || error).slice(0, 200);
    save();
    return false;
  }
  pending.push(answer);
  if (message.type === "search" || message.type === "listings") state.diag.sent += 1;
  return true;
}

// The extension's version, told once per connection and only when the helper asks for it
// (its answer to a hello says "ask_version": an older Windhover never asks, so it never
// gets a message it doesn't know). Windhover compares it with the extension it ships and
// says "Press Reload" when this one is older.
let versionToldTo = null;

function tellVersion() {
  if (!port || versionToldTo === port) return;
  versionToldTo = port;
  send({ v: FORMAT.version, type: "version", extension: chrome.runtime.getManifest().version });
}

function onHostMessage(answer) {
  if (!answer || typeof answer !== "object" || answer.type !== "status") return;
  state.status = answer.app ? "connected" : "appClosed";
  const waiting = pending.shift();
  if (answer.ask_version === true) tellVersion();
  if (waiting) {   // a click: its line beside the buttons; not counted as listings passed on
    waiting(answer.dropped === true ? { ok: false, text: CLICK_TEXT.refused }
      : answer.app !== true ? { ok: false, text: CLICK_TEXT.appClosed }
        : { ok: true, text: null });
  } else if (Number.isInteger(answer.accepted) && answer.accepted > 0) {
    state.passed += answer.accepted;
    state.diag.accepted += answer.accepted;
  }
  if (answer.dropped === true) {
    state.dropped += 1;
    state.diag.helperDropped += 1;
    const reason = typeof answer.reason === "string" && /^[a-z_]{1,20}$/.test(answer.reason)
      ? answer.reason : "other";
    tally("helperReasons", reason);
  }
  save();
}

function fromTradePage(sender) {
  return sender.id === chrome.runtime.id && sender.tab && sender.frameId === 0
    && typeof sender.url === "string" && sender.url.startsWith(PAGE_START);
}

function fromPopup(sender) {
  return sender.id === chrome.runtime.id && !sender.tab
    && typeof sender.url === "string" && sender.url === chrome.runtime.getURL("popup.html");
}

function handleDiag(d) {
  if (!d || typeof d !== "object") return;
  if (d.kind === "ready") {
    state.diag.pages += 1;
    state.diag.page = d;
  } else if (d.kind === "timing") {
    tally("timing", `${d.api} via ${d.how} (${d.status})`);
  } else if (d.kind === "seen") {
    tally("seen", `${d.api} via ${d.how} (${d.status}${d.type ? ", " + d.type : ""})`);
  }
  save();
}

// What happened to one answer of the page: how many listings it had, how many were passed
// on and why the rest were left out. Shown in the popup; a note with the counts and reason
// codes goes to the helper's log (not while switched off, which talks to nothing, and not
// for live searches, which are left alone entirely).
function record(what, seen, passed, reasons) {
  const d = state.diag;
  d.listingsSeen += seen;
  d.listingsPassed += passed;
  for (const k of Object.keys(reasons)) d.dropped[k] = (d.dropped[k] || 0) + reasons[k];
  d.last = { what, seen, passed, reasons };
  save();
  if (reasons.off || reasons.live || reasons.not_asked) return;   // the helper hears nothing
  const note = buildDropped(what, seen, passed, reasons);
  if (note) send(note);
}

// A page's answer. Only a page Windhover opened with a marker passes its search's answers on
// (relay.js decides and sends the rest as "unasked": a count, never the answer).
function handlePage(m) {
  const what = m.kind === "search" || m.what === "search" ? "search" : "fetch";
  if (!state.on) return record(what, 0, 0, { off: 1 });
  if (m.kind === "unasked" || !validMarker(m.marker)) {
    const seen = Number.isInteger(m.seen) && m.seen >= 0 ? Math.min(m.seen, 1000) : 0;
    return record(what, seen, 0, { not_asked: Math.max(seen, 1) });
  }
  if (isLivePath(m.path)) return record(what, 0, 0, { live: 1 });
  if (!String(m.path).startsWith(FORMAT.page_prefix)) return record(what, 0, 0, { not_trade2: 1 });
  let data;
  try {
    data = JSON.parse(m.text);
  } catch (_) {
    return record(what, 0, 0, { not_json: 1 });
  }
  const seen = what === "fetch" && data && Array.isArray(data.result) ? data.result.length : 0;
  const all = (code) => record(what, seen, 0, { [code]: Math.max(seen, 1) });
  let api;
  try {
    api = new URL(m.url, FORMAT.origin);
  } catch (_) {
    return all("odd_address");
  }
  if (api.origin !== FORMAT.origin) return all("other_site");
  if (what === "search") {
    const league = leagueOf(api.pathname) || leagueOf(m.path);
    if (!league) return all("no_league");
    const message = buildSearch(data, league, m.marker);
    if (!message) return all("no_search_id");
    state.diag.built.search = (state.diag.built.search || 0) + 1;
    send(message);
    return record(what, 0, 0, {});
  }
  const league = leagueOf(m.path);
  if (!league) return all("no_league");
  const searchId = api.searchParams.get("query");
  if (!searchId) return all("no_search_id");
  const report = {};
  const message = buildListings(data, league, searchId, m.marker, report);
  if (message) {
    state.diag.built.listings = (state.diag.built.listings || 0) + 1;
    send(message);
  }
  return record(what, report.seen, report.passed, report.reasons);
}

// A click on a row's Compare or Copy for PoB (buttons.js, through relay.js): that one listing
// goes to Windhover; `reply` gets the line the page shows beside the buttons.
function handleClick(m, sender, reply) {
  if (!state.buttons) return reply({ ok: false, text: CLICK_TEXT.off });
  let path = "";
  try {
    path = new URL(sender.url).pathname;
  } catch (_) {
    path = "";
  }
  if (isLivePath(path)) return reply({ ok: false, text: CLICK_TEXT.live });
  const problem = {};
  const message = buildClick(m.action, m.entry, leagueOf(path), problem);
  if (!message) {
    const why = FORMAT.drop_reasons[problem.reason] || "an odd listing";
    return reply({ ok: false, text: `Not sent: ${why}` });
  }
  tally("built", message.type);
  save();
  const done = (answer) => reply(answer.ok ? { ok: true, text: CLICK_TEXT[message.type] }
    : answer);
  if (!send(message, done)) {
    reply({ ok: false, text: CLICK_TEXT[state.status] || CLICK_TEXT.hostError });
  }
}

// Every trade tab hears whether the buttons are on.
function tellButtons() {
  for (const tabPort of tradeTabs.values()) {
    try {
      tabPort.postMessage({ buttons: state.buttons });
    } catch (_) {
      // the tab is going
    }
  }
}

function handlePopup(m) {
  if (m.ask === "set" || m.ask === "buttons") {
    if (m.ask === "set") state.on = m.on === true;
    else {
      state.buttons = m.on === true;
      tellButtons();
    }
    if (!state.on && !state.buttons) closePort();
    else if (tradeTabs.size) send({ v: FORMAT.version, type: "hello" });
    save();
  } else if (m.ask === "check" && (state.on || state.buttons) && tradeTabs.has(m.tabId)) {
    send({ v: FORMAT.version, type: "hello" });   // only asks whether Windhover is running
  }
  if (m.ask === "reset") {
    state.diag = newDiag();
    state.passed = 0;
    save();
  }
  if (!tradeTabs.has(m.tabId)) return { trade: false, text: ELSEWHERE };
  return { trade: true, on: state.on, buttons: state.buttons, status: state.status,
           passed: state.passed,
           text: describe(), diag: state.diag, reasons: FORMAT.drop_reasons };
}

// A trade tab's page loaded (its relay connects) or went (the port closes: the page closed,
// reloaded or left the site).
chrome.runtime.onConnect.addListener((tabPort) => {
  const sender = tabPort.sender || {};
  if (tabPort.name !== "trade-tab" || !fromTradePage(sender)) {
    tabPort.disconnect();
    return;
  }
  const tabId = sender.tab.id;
  tradeTabs.set(tabId, tabPort);
  tabPort.onDisconnect.addListener(() => {
    if (tradeTabs.get(tabId) !== tabPort) return;
    tradeTabs.delete(tabId);
    tabOff(tabId);
    if (!tradeTabs.size) closePort();   // the last trade tab went: the helper ends
  });
  ready.then(() => {
    tabOn(tabId);
    if (!tradeTabs.has(tabId)) return;
    try {
      tabPort.postMessage({ buttons: state.buttons });
    } catch (_) {
      // the tab is going
    }
    if (state.on || state.buttons) send({ v: FORMAT.version, type: "hello" });
  });
});

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m || typeof m !== "object") return false;
  if (m.tag === TAG && m.kind === "click" && fromTradePage(sender)) {
    ready.then(() => handleClick(m, sender, reply));
    return true;   // the answer comes after the helper's
  }
  if (m.tag === TAG && fromTradePage(sender)) {
    ready.then(() => {   // after the session state is read
      if (m.kind === "diag") {
        handleDiag(m.diag);
        return;
      }
      handlePage(m);
    });
    return false;
  }
  if (m.popup === true && fromPopup(sender)) {
    ready.then(() => reply(handlePopup(m)));
    return true;   // the answer comes later
  }
  return false;
});
