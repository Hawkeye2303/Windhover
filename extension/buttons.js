// Windhover trade bridge: the Compare and Copy for PoB buttons on the trade page's listing
// rows (feature/trade-site-compare). A classic content script in the extension's own
// isolated context, loaded before relay.js, which starts it (windhoverButtons: a global of
// that context only, which the page's own scripts never see).
//
// The narrow rule (CLAUDE.md section 1, the user's decision of 2026-12-18): the extension
// may add its own small, clearly marked buttons to listing rows. It never clicks, submits
// or changes the site's own elements, and never reads item data from the page's markup:
// item data only comes from the JSON the page already loaded. It reads a row's listing id
// only to attach its buttons.
//
// So, exactly:
// - it looks for elements carrying a data-id attribute and reads only that attribute; a row
//   whose id is a listing of the page's own fetch answers (relay.js keeps them, in memory,
//   for this page only) gets one element of ours: <windhover-tools>, whose closed shadow
//   root holds our mark and two buttons, styled by us alone;
// - where it goes (1.0.8.4, the user's request after the test on the real site): directly
//   under the row's own buttons ("Travel to Hideout", "Ignore Player"). To find them it asks
//   the row which of its elements are buttons and walks up from the last to the element
//   that also holds the one before it (only which elements: never their text, attributes
//   or style); ours
//   is inserted after that element, inside the row. A row without buttons gets ours at its
//   end, as before. The site's elements themselves are never changed, moved or restyled;
// - nothing else of the page is read, changed, moved, styled or removed; only our own
//   elements are ever removed (the popup's switch, or the row re-rendered without them);
// - a click on one of our buttons is stopped there (the row never sees it) and sends only
//   that listing, once: Compare (the build comparison in Windhover) or Copy for PoB
//   (Windhover writes its item text to the clipboard). Nothing runs on scroll or load
//   but adding the buttons; no request, no timer that repeats.
var windhoverButtons = (() => {
  "use strict";
  const ID_ATTR = "data-id";
  const TAG_NAME = "windhover-tools";
  const MARK = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxMjAgMTIwIj48cGF0aCBmaWxsPSIjZDZiMjc1IiBmaWxsLXJ1bGU9ImV2ZW5vZGQiIGQ9Ik02MCAyTDkzLjY5IDI5LjIxQzg3LjczIDQwLjc4IDgxLjgyIDUyLjM3IDc2IDY0QzczLjI2IDU5LjE3IDcwLjk3IDUzLjk0IDcwLjMyIDQ4LjM3QzcwLjA0IDQ1LjkzIDcwLjAxIDQzLjI5IDcxIDQxQzcyLjEzIDQxLjAxIDczLjI3IDQwLjk5IDc0LjQgNDFDNzQuNjIgNDEgNzUgNDEuMTkgNzUuMiA0MS4yOUM3Ni43NyA0Mi4xMSA3Ny4zOCA0My45NiA3Ny42IDQ1LjZDNzguMzYgNDQuNzQgNzkuMDIgNDMuOCA3OS41IDQyLjc1QzgyLjExIDM3LjA3IDc4LjYxIDMwLjgzIDc0LjcxIDI2LjcxQzcwLjggMjIuNTkgNjUuMjEgMjAuNDggNTkuNjEgMjAuMDhDNTcuNTkgMTkuOTMgNTUuNTYgMTkuOTggNTMuNTggMjAuNDNDNTAuODMgMjEuMDUgNDguMjQgMjIuMzYgNDYuMTUgMjQuMjZDNDQuOTggMjUuMzEgNDMuOTcgMjYuNTUgNDMuMTYgMjcuODlDNDIuNDcgMjkuMDMgNDEuOTEgMzAuMjQgNDEuNSAzMS41QzQwLjcxIDMzLjk0IDQwLjYyIDM3LjI1IDQxLjE0IDM5Ljc1QzQxLjQyIDQxLjEgNDEuOCA0MS44OCA0Mi4yMSA0My4xMkM0Mi43MyA0NC43NCA0My4xNSA0Ni4zOCA0My41IDQ4LjA0QzQ0LjU5IDUzLjI4IDQ0Ljg1IDU4LjcgNDQgNjRDMzguMTggNTIuMzcgMzIuMjcgNDAuNzggMjYuMzEgMjkuMjFMNjAgMlpNMTA0LjQxIDM3Ljg3TDExMiA0NEw2MCAxMThMOCA0NEwxNS41OSAzNy44N0MyNyA1NC45NSAzOC40NyA3MiA1MCA4OUw2MCA3Nkw3MCA4OUM4MS41MyA3MiA5MyA1NC45NSAxMDQuNDEgMzcuODdaTTcwLjEzIDI4LjM4QzcwLjk2IDI5LjUgNzEuMDIgMzEuMDIgNzAuMjggMzIuMkM2OS41NSAzMy4zOCA2OC4xNiAzNCA2Ni43OSAzMy43NEM2NS40MSAzMy40OSA2NC4zMyAzMi40MyA2NC4wNiAzMS4wNkM2My43OSAyOS42OSA2NC4zOSAyOC4yOSA2NS41NyAyNy41NEw3MC4xMyAyOC4zOFoiLz48L3N2Zz4NCg==";   // icons/logo.svg, the app's logo (a test compares)
  const MARK_1X = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAA4AAAAOCAYAAAAfSC3RAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAsElEQVQoka1SMQ7CMAw8+gX+AFKkLjBUjAysmfsRf4A1n+gb/JQOlmDsiMQHWGBJKze124VbcrZzPkcO4ECYGmFqvPrOET0AHHL4DDEdN4XC9M30AuAG4A4AISbTZBIpIYRpb+UBoCq0Vx2EmN5eTTv1xaiLKYSpH3ml5q/z3XPR9wXglHm9eKswtaWb4dyuFQcjP6w1ncT57ISp0zkN7wPMLlo7LNcx4uPwbVhL/wt+GHxklQ4q85IAAAAASUVORK5CYII=";   // icons/mark-14.png, pixel-tuned (a test compares)
  const UNIDENTIFIED = "can't compare unidentified items";
  const DONE = { compare: "Sent", copy: "Copied" };
  const SHOWN_MS = { ok: 1500, bad: 4000 };   // how long a click's answer stays on its button
  // The site's own small buttons, measured on the real page (1.0.8.4): 22 px high, a 1 px
  // #444 border, #222 fill, beige text, 12 px on an 18 px line, 5 px each side. The font is
  // the page's own, inherited (font-family and font-variant), so the site's small caps there.
  // Laid out like the site's two above (1.0.8.5): the mark (14 px, centred on the text) and
  // Compare at the left edge, Copy for PoB at the right; 4 px under them.
  const STYLE = `
    :host { all: initial; display: flex; flex-wrap: wrap; align-items: center; margin: 4px 0 2px;
            font-family: inherit; font-variant: inherit; }
    .mark { width: 14px; height: 14px; flex: none; margin-right: 4px;
            background: url("${MARK}") center / 14px 14px no-repeat;
            background-image: image-set(url("${MARK_1X}") 1x, url("${MARK}") 2x); }
    button + button { margin-left: auto; }   /* Copy for PoB under the site's right button */
    .status:not(:empty) { flex-basis: 100%; margin: 3px 0 0; }
    button { font-family: inherit; font-variant: inherit; font-size: 12px; line-height: 18px; height: 22px;
             box-sizing: border-box; padding: 1px 5px; margin: 0; white-space: nowrap;
             color: #e9cf9f; background: #222; border: 1px solid #444; border-radius: 0;
             cursor: pointer; display: inline-grid; }
    button > span { grid-area: 1 / 1; text-align: center; }
    button .flash { visibility: hidden; }
    button.flashing .label { visibility: hidden; }
    button.flashing .flash { visibility: visible; }
    button.bad .flash { color: #f0a08a; }
    button:hover:not(:disabled):not(.flashing) { background: #2e2e2e; border-color: #6a6a6a;
             color: #fff2d6; }
    button:active:not(:disabled):not(.flashing) { background: #181818; border-color: #555;
             box-shadow: inset 0 2px 3px rgba(0, 0, 0, 0.6); }
    button:focus-visible { outline: 1px solid #a7864a; outline-offset: 1px; }
    button:disabled { color: #6f685c; border-color: #333; background: #1c1c1c; cursor: default; }
    button.flashing { cursor: default; }
    .status { color: #b9ad95; font-size: 11px; white-space: nowrap; }`;

  // listing(id): the page's JSON entry of that listing, or null. click(action, id): a
  // promise of {ok, text} (the answer shown on the button for a moment).
  function start(listing, click) {
    let on = false;
    let scheduled = false;
    const hosts = new WeakMap();   // row -> our element on it (a row the page dropped goes)
    const observer = new MutationObserver(() => schedule());

    function schedule() {
      if (!on || scheduled) return;
      scheduled = true;
      setTimeout(() => {   // one pass after the page's own changes settle (not repeating)
        scheduled = false;
        refresh();
      }, 50);
    }

    // The element holding the row's last two buttons of its own (on the trade site "Travel
    // to Hideout" and "Ignore Player", at the end of the row's right-hand panel; buttons of
    // the item box come before them): the lowest element around both, or a lone button's
    // parent; null when there is none. Which elements only: never their text, attributes or
    // style.
    function buttonLine(row) {
      const own = row.querySelectorAll("button");   // ours sit in a closed shadow root
      if (own.length === 0) return null;
      const last = own[own.length - 1];
      const other = own.length > 1 ? own[own.length - 2] : last;
      let line = last.parentNode;
      while (line && line !== row && !line.contains(other)) line = line.parentNode;
      return line && line !== row ? line : null;
    }

    function refresh() {
      if (!on) return;
      for (const row of document.querySelectorAll("[" + ID_ATTR + "]")) {
        const id = row.getAttribute(ID_ATTR);
        const entry = listing(id);
        if (!entry) continue;
        const ours = hosts.get(row);
        if (ours && row.contains(ours)) continue;   // still there
        const tools = build(id, entry);
        hosts.set(row, tools);
        const line = buttonLine(row);
        if (line) line.after(tools);   // our own element, under the site's buttons
        else row.append(tools);   // no buttons found: at the row's end
      }
    }

    function makeButton(text) {
      const button = document.createElement("button");
      button.type = "button";
      const label = document.createElement("span");
      label.className = "label";
      label.textContent = text;
      const flash = document.createElement("span");
      flash.className = "flash";
      button.append(label, flash);
      return { button, flash };
    }

    function build(id, entry) {
      const tools = document.createElement(TAG_NAME);
      tools.setAttribute("title", "Windhover: compare this item with your Path of Building "
        + "build, or copy it for Path of Building");
      const root = tools.attachShadow({ mode: "closed" });
      const style = document.createElement("style");
      style.textContent = STYLE;
      const mark = document.createElement("span");
      mark.className = "mark";
      mark.setAttribute("title", "Windhover");
      const compare = makeButton("Compare");
      const copy = makeButton("Copy for PoB");
      const status = document.createElement("span");
      status.className = "status";
      root.append(style, mark, compare.button, copy.button, status);
      const item = entry.item && typeof entry.item === "object" ? entry.item : {};
      if (item.identified === false) {
        compare.button.disabled = copy.button.disabled = true;
        compare.button.setAttribute("title", "Windhover can't compare unidentified items: "
          + "their modifiers are hidden.");
        copy.button.setAttribute("title", "Windhover can't copy unidentified items: their "
          + "modifiers are hidden.");
        status.textContent = UNIDENTIFIED;
        return tools;
      }
      compare.button.setAttribute("title", "Compare this item with your build in Windhover "
        + "(Path of Building on this PC). Sends only this listing to Windhover; nothing to the "
        + "site.");
      copy.button.setAttribute("title", "Copy this item as text for Path of Building "
        + "(Windhover writes it to the clipboard). Sends only this listing to Windhover.");
      let busy = false;   // from a click until its answer has been shown
      const press = (one, action) => one.button.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();   // the row never sees our click
        if (busy) return;
        busy = true;
        const show = (text, bad) => {
          one.flash.textContent = text;
          one.button.className = bad ? "flashing bad" : "flashing";
        };
        show("Sending…", false);
        Promise.resolve(click(action, id)).then((answer) => {
          const a = answer && typeof answer === "object" ? answer : {};
          if (a.ok) show(DONE[action], false);
          else show(typeof a.text === "string" && a.text ? a.text : "Not sent", true);
          return a.ok ? SHOWN_MS.ok : SHOWN_MS.bad;
        }, () => {
          show("The extension was reloaded: reload this page", true);
          return SHOWN_MS.bad;
        }).then((ms) => {
          setTimeout(() => {   // the label returns (one short wait per click, not repeating)
            one.flash.textContent = "";
            one.button.className = "";
            busy = false;
          }, ms);
        });
      });
      press(compare, "compare");
      press(copy, "copy");
      return tools;
    }

    function setOn(value) {
      const next = value === true;
      if (next === on) return;
      on = next;
      if (on) {
        observer.observe(document.documentElement, { childList: true, subtree: true });
        refresh();
      } else {
        observer.disconnect();
        for (const tools of document.querySelectorAll(TAG_NAME)) tools.remove();   // only ours
      }
    }

    return { setOn, refresh: () => schedule(), isOn: () => on };
  }

  return { start };
})();
