// Windhover trade bridge: the strict message format (used by background.js).
//
// What leaves the browser is only what is built here: a search's id and total and the
// marker of the page the app opened (feature/trade-site-compare: listings go to the app only
// when it asked for them), and per listing its id, price, listed time, buyout fee, the seller's
// account name and online state, and the item's own data. Everything else the page received
// (whispers and their tokens, stash names, character names, notes, any unknown field) is
// dropped here. The native host and the app check the same format again
// (src/windhover/browser/messages.py) and drop any message that doesn't fit.
//
// FORMAT is plain JSON on purpose: tests/test_browser_extension.py reads it and checks that
// it equals the app's own copy.

export const FORMAT = {
  "host": "windhover.trade_bridge",
  "version": 1,
  "origin": "https://www.pathofexile.com",
  "page_prefix": "/trade2/search/poe2/",
  "item_keys": [
    "name", "typeLine", "baseType", "rarity", "frameType", "ilvl", "icon", "w", "h",
    "identified", "corrupted", "doubleCorrupted", "mirrored", "fractured", "desecrated",
    "duplicated", "sanctified", "properties", "requirements", "implicitMods", "explicitMods",
    "runeMods", "enchantMods", "utilityMods", "sockets", "socketedItems", "stackSize",
    "maxStackSize", "extended", "flavourText", "descrText", "grantedSkills", "pseudoMods"
  ],
  "socketed_keys": ["socket", "name", "typeLine", "baseType", "icon", "frameType"],
  "granted_keys": ["name", "values"],
  "drop_reasons": {
    "off": "switched off",
    "live": "live search",
    "not_trade2": "not a PoE2 trade search page",
    "not_json": "the answer isn't JSON",
    "odd_address": "odd address",
    "other_site": "other site",
    "no_league": "no league in the address",
    "no_search_id": "no search id",
    "no_result": "no result list in the answer",
    "gone": "listing gone from the site",
    "no_id": "no listing id",
    "no_item": "no item data",
    "too_deep": "too deep",
    "text_too_long": "a text too long",
    "list_too_long": "a list too long",
    "too_many_keys": "too many fields",
    "key_too_long": "a field name too long",
    "odd_value": "an odd value",
    "over_count": "more than 20 in one answer",
    "over_size": "message over 1 MB",
    "not_asked": "not asked for by the app"
  },
  "max_reported": 1000,
  "max_listings": 20,
  "max_listing_id": 128,
  "max_search_id": 4096,
  "max_league": 64,
  "max_string": 2000,
  "max_list": 200,
  "max_keys": 64,
  "max_key": 64,
  "max_depth": 8,
  "max_message": 1048576,
  "marker_key": "windhover-ask",
  "marker_length": [16, 64],
  "click_types": ["compare", "copy"]
};

const LISTING_ID = /^[A-Za-z0-9]+$/;
const SEARCH_ID = /^[A-Za-z0-9+/_=-]+$/;

// A JSON value within the limits, or undefined when it isn't one (then the caller drops
// what it belongs to: nothing is cut to fit). `problem`, when given, gets the first reason
// (a key of FORMAT.drop_reasons) for the popup and the helper's log (v0.74.2).
export function cleanValue(value, depth, problem) {
  const fail = (reason) => {
    if (problem && !problem.reason) problem.reason = reason;
    return undefined;
  };
  if (depth > FORMAT.max_depth) return fail("too_deep");
  if (value === null || typeof value === "boolean") return value;
  if (typeof value === "number") return Number.isFinite(value) ? value : fail("odd_value");
  if (typeof value === "string") {
    return value.length <= FORMAT.max_string ? value : fail("text_too_long");
  }
  if (Array.isArray(value)) {
    if (value.length > FORMAT.max_list) return fail("list_too_long");
    const out = [];
    for (const v of value) {
      const c = cleanValue(v, depth + 1, problem);
      if (c === undefined) return fail("odd_value");
      out.push(c);
    }
    return out;
  }
  if (typeof value === "object") {
    const keys = Object.keys(value);
    if (keys.length > FORMAT.max_keys) return fail("too_many_keys");
    const out = {};
    for (const k of keys) {
      if (k.length > FORMAT.max_key) return fail("key_too_long");
      const c = cleanValue(value[k], depth + 1, problem);
      if (c === undefined) return fail("odd_value");
      out[k] = c;
    }
    return out;
  }
  return fail("odd_value");
}

function shortText(value, max) {
  return typeof value === "string" && value.length > 0 && value.length <= max ? value : null;
}

function finite(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

// What sits in the sockets, reduced to what the app keeps of it (pricing/trade.py
// SOCKETED_KEYS): which socket, the name and its icon. A granted skill gem carries its
// whole description (gemTabs, nine levels deep), which would push the listing past the
// nesting limit (v0.74.2: every Ordained of the first test was dropped for it). The skills
// the item grants (1.0.12.4, GRANTED_KEYS) likewise: only the words shown on the item.
function reduced(value, keys) {
  if (!Array.isArray(value)) return value;
  const out = [];
  for (const entry of value) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) continue;
    const kept = {};
    for (const k of keys) if (k in entry) kept[k] = entry[k];
    out.push(kept);
  }
  return out;
}

// One fetched listing in the strict format, or null (then `problem.reason` says why).
// The listing is built from scratch: only the fields named here are copied; everything
// else the site sent (hideout_token, whisper and its token, stash name and position,
// method, the item's id, note, league, …) is never copied.
export function cleanListing(entry, problem) {
  const fail = (reason) => {
    if (problem && !problem.reason) problem.reason = reason;
    return null;
  };
  if (!entry || typeof entry !== "object" || entry.gone) return fail("gone");
  const id = shortText(entry.id, FORMAT.max_listing_id);
  if (!id || !LISTING_ID.test(id)) return fail("no_id");
  const src = entry.listing && typeof entry.listing === "object" ? entry.listing : {};
  const listing = {};
  const indexed = shortText(src.indexed, 40);
  if (indexed) listing.indexed = indexed;
  if (src.price && typeof src.price === "object") {
    const price = {};
    const type = shortText(src.price.type, 20);
    const currency = shortText(src.price.currency, 40);
    const amount = finite(src.price.amount);
    if (type) price.type = type;
    if (currency) price.currency = currency;
    if (amount !== null) price.amount = amount;
    listing.price = price;
  }
  const fee = finite(src.fee);
  if (fee !== null) listing.fee = fee;
  const account = src.account && typeof src.account === "object" ? src.account : {};
  const seller = {};
  const name = shortText(account.name, 64);
  if (name) seller.name = name;
  if (account.online && typeof account.online === "object") {
    const status = shortText(account.online.status, 20);
    seller.online = status ? { status } : {};
  } else {
    seller.online = null;
  }
  listing.account = seller;
  const item = {};
  const raw = entry.item;
  if (!raw || typeof raw !== "object") return fail("no_item");
  for (const key of FORMAT.item_keys) {
    if (!(key in raw)) continue;
    let value = raw[key];
    if (key === "socketedItems") value = reduced(value, FORMAT.socketed_keys);
    if (key === "grantedSkills") {
      if (!Array.isArray(value)) continue;   // an odd one never costs the listing
      value = reduced(value, FORMAT.granted_keys);
    }
    const c = cleanValue(value, 1, problem);
    if (c === undefined) return fail("odd_value");   // too big or odd: it stays here
    item[key] = c;
  }
  return { id, listing, item };
}

// The page's fetch answer as a "listings" message for the app's marked search, or null.
// `report`, when given, gets {seen, passed, reasons: {reason: how many}} for what was left
// out (v0.74.2).
export function buildListings(data, league, searchId, marker, report) {
  const r = report || {};
  r.seen = data && Array.isArray(data.result) ? data.result.length : 0;
  r.passed = 0;
  r.reasons = {};
  const drop = (reason, n) => { r.reasons[reason] = (r.reasons[reason] || 0) + n; };
  if (!data || !Array.isArray(data.result)) {
    drop("no_result", 1);
    return null;
  }
  if (!validLeague(league)) {
    drop("no_league", Math.max(r.seen, 1));
    return null;
  }
  if (!validSearchId(searchId)) {
    drop("no_search_id", Math.max(r.seen, 1));
    return null;
  }
  if (!validMarker(marker)) {
    drop("not_asked", Math.max(r.seen, 1));
    return null;
  }
  if (r.seen > FORMAT.max_listings) drop("over_count", r.seen - FORMAT.max_listings);
  const listings = [];
  for (const entry of data.result.slice(0, FORMAT.max_listings)) {
    const problem = {};
    const listing = cleanListing(entry, problem);
    if (listing) listings.push(listing);
    else drop(problem.reason || "odd_value", 1);
  }
  while (listings.length) {
    const message = { v: FORMAT.version, type: "listings", league, search_id: searchId,
                      marker, listings };
    if (JSON.stringify(message).length <= FORMAT.max_message) {
      r.passed = listings.length;
      return message;
    }
    listings.pop();   // never more than the limit: the last ones stay here
    drop("over_size", 1);
  }
  return null;
}

// A note for the helper's log about what was left out (v0.74.2): counts and reason codes
// only, never listing data.
export function buildDropped(what, seen, passed, reasons) {
  const count = (n) => Math.min(Math.max(Number.isInteger(n) ? n : 0, 0), FORMAT.max_reported);
  const kept = {};
  for (const k of Object.keys(reasons || {})) {
    if (k in FORMAT.drop_reasons && count(reasons[k]) > 0) kept[k] = count(reasons[k]);
  }
  if (!Object.keys(kept).length) return null;
  return { v: FORMAT.version, type: "dropped", what: what === "search" ? "search" : "fetch",
           seen: count(seen), passed: count(passed), reasons: kept };
}

// The page's search answer as a "search" message for the app's marked search, or null.
// (Until feature/trade-site-compare it also carried the page's ?q= and the query the page
// sent, so the app could tell which search it was; the marker says that now.)
export function buildSearch(data, league, marker) {
  if (!data || typeof data !== "object" || !validSearchId(data.id) || !validLeague(league)
      || !validMarker(marker)) {
    return null;
  }
  const total = Number.isInteger(data.total) && data.total >= 0 ? data.total : 0;
  return { v: FORMAT.version, type: "search", league, search_id: data.id, total, marker };
}

// One clicked listing (the extension's Compare or Copy for PoB button) as a "compare" or
// "copy" message, or null (then `problem.reason` says why). Built from the listing's JSON
// the page loaded, through the same cleaner as every listing.
export function buildClick(type, entry, league, problem) {
  if (!FORMAT.click_types.includes(type)) return null;
  if (!validLeague(league)) {
    if (problem && !problem.reason) problem.reason = "no_league";
    return null;
  }
  const listing = cleanListing(entry, problem);
  if (!listing) return null;
  const message = { v: FORMAT.version, type, league, listing };
  if (JSON.stringify(message).length > FORMAT.max_message) {
    if (problem && !problem.reason) problem.reason = "over_size";
    return null;
  }
  return message;
}

// The marker the app put into the address's fragment ("#windhover-ask=<marker>"), or null.
// Only its form is checked here; only the app knows which markers it issued.
export function markerOf(hash) {
  const text = String(hash || "").replace(/^#/, "");
  for (const part of text.split("&")) {
    const at = part.indexOf("=");
    if (at > 0 && part.slice(0, at) === FORMAT.marker_key) {
      const value = part.slice(at + 1);
      return validMarker(value) ? value : null;
    }
  }
  return null;
}

export function validMarker(value) {
  const [low, high] = FORMAT.marker_length;
  return typeof value === "string" && value.length >= low && value.length <= high
    && /^[A-Za-z0-9_-]+$/.test(value);
}

export function validSearchId(value) {
  return typeof value === "string" && value.length > 0
    && value.length <= FORMAT.max_search_id && SEARCH_ID.test(value);
}

export function validLeague(value) {
  return typeof value === "string" && value.length > 0 && value.length <= FORMAT.max_league
    && !/[\u0000-\u001f\u007f]/.test(value);
}

// The league from a trade page's or API's path: /trade2/search/poe2/<league>/… or
// /api/trade2/search/[poe2/]<league>.
export function leagueOf(path) {
  const parts = String(path || "").split("/").filter(Boolean);
  let i = parts.indexOf("search");
  if (i < 0) return null;
  i += 1;
  if (parts[i] === "poe2") i += 1;
  if (i >= parts.length) return null;
  try {
    return decodeURIComponent(parts[i]);
  } catch (_) {
    return null;
  }
}

// A live search page (…/<search id>/live): never passed on (CLAUDE.md section 1: no
// live-search monitoring, also not through the user's page).
export function isLivePath(path) {
  return /\/live\/?$/.test(String(path || ""));
}
