// Windhover trade bridge: the popup. It shows the status and has the two switches (reading
// listings when Windhover asks; the Compare and Copy buttons); it only talks to the
// extension's own service worker.
(() => {
  "use strict";
  const status = document.getElementById("status");
  const on = document.getElementById("on");
  const buttons = document.getElementById("buttons");
  const diag = document.getElementById("diag");
  const reset = document.getElementById("reset");

  function yes(value) {
    return value ? "yes" : "NO";
  }

  function lines(group) {
    const keys = Object.keys(group || {});
    return keys.length ? keys.map((k) => `  ${k}: ${group[k]}`).join("\n") : "  none";
  }

  // "What it saw" (v0.74.2): counts and words only, never listing data.
  // "too deep (10), no league in the address (1)"
  function why(reasons, texts) {
    return Object.keys(reasons || {})
      .map((k) => `${(texts && texts[k]) || k.replace(/_/g, " ")} (${reasons[k]})`)
      .join(", ");
  }

  // One answer: "fetch: 10 seen, 0 passed on: too deep (10)".
  function answerLine(a, texts) {
    if (!a) return "none yet";
    const left = why(a.reasons, texts);
    if (a.what === "search") {
      return left ? `search: not passed on: ${left}` : "search: passed on";
    }
    return `fetch: ${a.seen} seen, ${a.passed} passed on` + (left ? `: ${left}` : "");
  }

  function describeDiag(d, texts) {
    if (!d) return "";
    const page = d.page;
    const out = [`Trade pages with the bridge loaded: ${d.pages}`];
    if (page) {
      out.push(`  hooks in before the page's API requests: ${yes(page.before === 0)}`
               + ` (page state: ${page.state})`);
      out.push(`  fetch was the browser's own: ${yes(page.fetchNative)}`);
      out.push(`  XMLHttpRequest was the browser's own: ${yes(page.xhrNative)}`
               + ` (open: ${yes(page.openNative)}, send: ${yes(page.sendNative)})`);
    }
    out.push("Requests the page made (its own timing list):", lines(d.timing));
    out.push("Answers the hooks saw:", lines(d.seen));
    out.push(`Last answer: ${answerLine(d.last, texts)}`);
    out.push(`All answers: ${d.listingsSeen} listings seen, ${d.listingsPassed} passed on`
             + (Object.keys(d.dropped || {}).length
               ? `; left out: ${why(d.dropped, texts)}` : ""));
    out.push(`Built: ${Object.keys(d.built || {}).map((k) => `${k} ${d.built[k]}`).join(", ")
             || "none"}`);
    out.push(`Sent to the helper: ${d.sent}; listings accepted: ${d.accepted};`
             + ` dropped by the helper: ${d.helperDropped}`
             + (d.helperDropped ? ` (${why(d.helperReasons)})` : ""));
    if (d.lastError) out.push(`Last error: ${d.lastError}`);
    return out.join("\n");
  }

  // Only on a trade tab (v0.74.3): elsewhere the popup says only that.
  const main = document.getElementById("main");
  const elsewhere = document.getElementById("elsewhere");
  let tabId = -1;

  function show(answer) {
    if (!answer) return;
    main.hidden = answer.trade !== true;
    elsewhere.hidden = answer.trade === true;
    if (answer.trade !== true) return;
    on.checked = answer.on === true;
    buttons.checked = answer.buttons === true;
    status.textContent = answer.text || "";
    status.dataset.state = answer.on || answer.buttons ? answer.status : "off";
    diag.textContent = describeDiag(answer.diag, answer.reasons);
  }

  function ask(message) {
    chrome.runtime.sendMessage(Object.assign({ popup: true, tabId }, message))
      .then(show, () => {});
  }

  on.addEventListener("change", () => ask({ ask: "set", on: on.checked }));
  buttons.addEventListener("change", () => ask({ ask: "buttons", on: buttons.checked }));
  reset.addEventListener("click", () => ask({ ask: "reset" }));
  // The active tab's id only (without the "tabs" permission the browser gives no address):
  // the service worker knows whether that tab is an open trade page.
  chrome.tabs.query({ active: true, currentWindow: true }).then((tabs) => {
    tabId = tabs && tabs[0] && Number.isInteger(tabs[0].id) ? tabs[0].id : -1;
    ask({ ask: "check" });
    // the host's answer to the check comes a moment later
    setTimeout(() => ask({ ask: "get" }), 600);
  }, () => show({ trade: false }));
})();
