/*
 * Kelhonic motion layer — built on Motion (motion.dev), the framework-free
 * version of Framer Motion. One file for every part of the platform:
 *
 *   site    public website: hero entrance, scroll reveals, card lift,
 *           button press, counters, panels, cookie notice
 *   dash    staff dashboard: quick page-in, number count-up, bars, badges
 *   portal  client portal: same as dash
 *   auth    sign-in pages: card rise
 *
 * Rules it keeps:
 *   - Nothing moves for people who ask their device for reduced motion.
 *   - Content is never hidden by CSS alone: if this script or Motion fails to
 *     load, a 2.5 s failsafe in <head> shows everything.
 *   - After each animation, inline styles are removed so the stylesheet stays
 *     in charge (hover states, dark mode, opacity rules).
 *   - Things already on screen when the page loads are only animated where the
 *     page asked for an entrance (hero, page header); everything else is shown
 *     as-is, so nothing flickers.
 */
(function () {
  "use strict";
  var root = document.documentElement;
  var me = document.currentScript;
  var scope = (me && me.dataset.scope) || "site";
  var M = window.Motion;
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function release() { root.classList.remove("kp-mo"); }
  if (!M || reduced) { release(); return; }

  var animate = M.animate, inView = M.inView, stagger = M.stagger, hover = M.hover, press = M.press, scroll = M.scroll;
  var EASE = [0.16, 1, 0.3, 1];           // long, soft landing
  var SPRING = { type: "spring", bounce: 0.25, visualDuration: 0.4 };
  var compact = scope !== "site";          // dashboard, portal, sign-in: quicker and smaller
  var DIST = compact ? 10 : 28;
  var DUR = compact ? 0.35 : 0.7;
  var GAP = compact ? 0.03 : 0.08;
  var MAX_GROUP = compact ? 14 : 24;      // stagger cap so long lists don't crawl

  var $$ = function (sel, ctx) { return Array.prototype.slice.call((ctx || document).querySelectorAll(sel)); };
  var vh = function () { return window.innerHeight || root.clientHeight; };
  function onScreen(el) {
    var r = el.getBoundingClientRect();
    return r.top < vh() && r.bottom > 0 && r.width > 0;
  }
  function visible(el) { return el.offsetParent !== null || getComputedStyle(el).position === "fixed"; }
  function clean(els) {
    (els.length === undefined ? [els] : els).forEach(function (el) {
      el.style.opacity = ""; el.style.transform = ""; el.style.transformOrigin = "";
    });
  }
  function run(els, keyframes, opts) {
    var a = animate(els, keyframes, opts);
    a.finished.then(function () { clean(els); }, function () { clean(els); });
    return a;
  }
  function claimed(el) { return el.hasAttribute("data-mo") || !!(el.parentElement && el.parentElement.closest("[data-mo]")); }
  function claim(el) { el.setAttribute("data-mo", ""); }

  // -------------------------------------------------------------------------
  // Scroll reveals
  // -------------------------------------------------------------------------
  function revealGroup(container, items) {
    items = items.filter(function (el) { return !claimed(el) && visible(el); });
    if (!items.length) return;
    claim(container);
    items.forEach(claim);
    if (onScreen(container) && !container.hasAttribute("data-mo-entrance")) {
      // Already visible on load: show it, don't flash it.
      return;
    }
    var targets = items.map(function (el) { return getComputedStyle(el).opacity; });
    items.forEach(function (el) { el.style.opacity = "0"; el.style.transform = "translateY(" + DIST + "px)"; });
    inView(container, function () {
      items.forEach(function (el, i) {
        var a = animate(el, { opacity: [0, +targets[i] || 1], y: [DIST, 0] },
                        { duration: DUR, ease: EASE, delay: Math.min(i, MAX_GROUP) * GAP });
        a.finished.then(function () { clean(el); }, function () { clean(el); });
      });
    }, { amount: 0.12, margin: "0px 0px -6% 0px" });
  }
  function revealEach(selector, ctx) {
    $$(selector, ctx).forEach(function (el) { revealGroup(el, [el]); });
  }

  // -------------------------------------------------------------------------
  // Counting numbers
  // -------------------------------------------------------------------------
  var fmt = new Intl.NumberFormat("en-KE");
  function countUp(el, target, decimals, prefix, suffix, duration) {
    var f = decimals ? new Intl.NumberFormat("en-KE", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : fmt;
    var final = el.textContent;
    animate(0, target, {
      duration: duration || 1.4, ease: EASE,
      onUpdate: function (v) { el.textContent = prefix + f.format(decimals ? v : Math.round(v)) + suffix; },
      onComplete: function () { el.textContent = final; }
    });
  }
  function counters(selector) {
    $$(selector).forEach(function (el) {
      if (el.children.length) return;
      var m = /^(\D*?)(-?[\d,]+(?:\.(\d+))?)(\D*)$/.exec(el.textContent.trim());
      if (!m) return;
      var n = parseFloat(m[2].replace(/,/g, ""));
      if (!isFinite(n) || n === 0) return;
      inView(el, function () { countUp(el, n, m[3] ? m[3].length : 0, m[1], m[4], compact ? 0.9 : 1.6); }, { amount: 0.6 });
    });
  }

  // -------------------------------------------------------------------------
  // Panels that open (chat, WhatsApp, call menu, cookie notice)
  // -------------------------------------------------------------------------
  function springOpen(el, from) {
    if (!el) return;
    var show = function () {
      el.style.transformOrigin = from === "bottom" ? "50% 100%" : "100% 100%";
      run(el, { opacity: [0, 1], scale: [0.94, 1], y: [from === "bottom" ? 24 : 12, 0] }, SPRING);
    };
    new MutationObserver(function (list) {
      list.forEach(function (m) { if (m.attributeName === "hidden" && !el.hidden) show(); });
    }).observe(el, { attributes: true, attributeFilter: ["hidden"] });
    if (!el.hidden && onScreen(el)) show();
  }

  // -------------------------------------------------------------------------
  // Touch feedback shared by every scope
  // -------------------------------------------------------------------------
  function pressable(selector) {
    $$(selector).forEach(function (el) {
      press(el, function (t) {
        animate(t, { scale: 0.96 }, { duration: 0.1 });
        return function () { run(t, { scale: 1 }, { type: "spring", bounce: 0.5, visualDuration: 0.25 }); };
      });
    });
  }
  function liftable(selector, px) {
    if (!window.matchMedia("(hover: hover)").matches) return;
    $$(selector).forEach(function (el) {
      hover(el, function (t) {
        animate(t, { y: -(px || 4) }, { type: "spring", bounce: 0.3, visualDuration: 0.3 });
        return function () { run(t, { y: 0 }, { type: "spring", bounce: 0.3, visualDuration: 0.3 }); };
      });
    });
  }
  function dropdowns() {
    document.addEventListener("shown.bs.dropdown", function (e) {
      var menu = e.target && e.target.parentElement && e.target.parentElement.querySelector(".dropdown-menu.show");
      if (menu) run(menu, { opacity: [0, 1], y: [-6, 0] }, { duration: 0.18, ease: EASE });
    });
  }
  function flashMessages(selector) {
    var els = $$(selector).filter(visible);
    if (els.length) run(els, { opacity: [0, 1], y: [-12, 0] }, { duration: 0.45, ease: EASE, delay: stagger(0.08, { startDelay: 0.15 }) });
  }
  function shakeFirstError() {
    var bad = document.querySelector(".is-invalid, .errorlist, .invalid-feedback.d-block");
    if (!bad) return;
    var box = bad.closest(".mb-3, .col-12, [class*='col-'], .kp-field, .d-field") || bad;
    animate(box, { x: [0, -8, 8, -5, 5, 0] }, { duration: 0.45, ease: "easeInOut", delay: 0.35 })
      .finished.then(function () { box.style.transform = ""; });
  }

  // -------------------------------------------------------------------------
  // Public website
  // -------------------------------------------------------------------------
  function splitWords(h) {
    if (!h || h.children.length) return [];
    var words = h.textContent.trim().split(/\s+/);
    h.setAttribute("aria-label", h.textContent.trim());
    h.textContent = "";
    return words.map(function (w, i) {
      var outer = document.createElement("span"); outer.className = "kp-w"; outer.setAttribute("aria-hidden", "true");
      var inner = document.createElement("span"); inner.textContent = w;
      outer.appendChild(inner); h.appendChild(outer);
      if (i < words.length - 1) h.appendChild(document.createTextNode(" "));
      return inner;
    });
  }

  function heroHome() {
    var hero = document.querySelector(".kp-hero");
    if (!hero) return;
    var col = hero.querySelector(".kp-hero__inner .col-lg-7");
    var parts = col ? Array.prototype.slice.call(col.children) : [];
    var h1 = col && col.querySelector("h1");
    var words = splitWords(h1);
    var rest = parts.filter(function (p) { return p !== h1; });
    rest.forEach(function (p) { p.style.opacity = "0"; });
    release();
    if (h1) h1.style.opacity = "";
    // The headline rises out of its own baseline, word by word.
    if (words.length) animate(words, { y: ["110%", "0%"] }, { duration: 0.9, ease: EASE, delay: stagger(0.06, { startDelay: 0.25 }) });
    var startRest = 0.35 + words.length * 0.06;
    rest.forEach(function (p, i) {
      run(p, { opacity: [0, 1], y: [18, 0] }, { duration: 0.7, ease: EASE, delay: (i === 0 ? 0.1 : startRest + i * 0.1) });
    });
    var markets = $$(".kp-hero__markets span", hero);
    if (markets.length) run(markets, { opacity: [0, 1], x: [-10, 0] }, { duration: 0.5, ease: EASE, delay: stagger(0.08, { startDelay: startRest + 0.5 }) });
    var board = hero.querySelector(".kp-board");
    if (board) {
      var rows = Array.prototype.slice.call(board.children);
      run(rows, { opacity: [0, 1], x: [36, 0] }, { duration: 0.7, ease: EASE, delay: stagger(0.07, { startDelay: 0.5 }) });
      claim(board);
    }
    claim(hero);
    // Gentle depth on large screens: the photo drifts slower than the page.
    var bg = hero.querySelector(".kp-hero__photo, .kp-hero__bg");
    if (bg && scroll && window.matchMedia("(min-width: 992px)").matches) {
      scroll(animate(bg, { y: [0, 90], scale: [1.04, 1.1] }, { ease: "linear" }), { target: hero, offset: ["start start", "end start"] });
    }
  }

  function pageHeader() {
    var head = document.querySelector(".kp-pagehead .container, .kf-top .container");
    if (!head) return;
    var parts = Array.prototype.slice.call(head.children).filter(visible);
    parts.forEach(function (p) { p.style.opacity = "0"; });
    release();
    run(parts, { opacity: [0, 1], y: [20, 0] }, { duration: 0.65, ease: EASE, delay: stagger(0.09, { startDelay: 0.05 }) });
    claim(head);
  }

  function site() {
    heroHome();
    pageHeader();
    release();
    var main = document.getElementById("main") || document.body;

    // Collections reveal as a cascade, one item after another.
    var groups = [".kp-stats__grid", ".kp-reasons", ".kp-values", ".kp-industries", ".kp-process", ".kp-team", ".kp-posts",
                  ".kp-offices", ".kp-offerings", ".kp-logos__row", ".kp-gallery", ".kp-checklist", ".kf-list", ".kp-slots",
                  ".kp-scope", ".kp-company"];
    groups.forEach(function (sel) {
      $$(sel, main).forEach(function (g) { revealGroup(g, Array.prototype.slice.call(g.children)); });
    });
    // Bootstrap grids inside sections.
    $$(".kp-section .row, .kf-intro .row, .kp-cta .row", main).forEach(function (row) {
      var cols = Array.prototype.slice.call(row.children).filter(function (c) { return /\bcol/.test(c.className); });
      if (cols.length) revealGroup(row, cols);
    });
    // Single blocks.
    revealEach(".kp-heading, .kp-note, .kp-form-panel, .kp-statement, .kp-prose, .kp-quote, .kp-cta, .kp-empty, .kf-none, .care-result, .kp-map, .kp-office-map", main);

    counters("[data-count-to]");
    liftable(".kp-service, .kp-project, .kp-post, .care-plan, .kp-offering, .kp-person, .kp-value, .kp-reason, .kp-office, .kp-industry, .kf-row, .kp-job", 4);
    pressable(".btn, .kf-trades label, .kp-callfab__btn, .kp-bot-float, .kp-wa-float");

    // Floating help buttons arrive one after another once the page has settled.
    var fabs = $$(".kp-callfab__btn, .kp-bot-float, .kp-wa-float").filter(visible);
    if (fabs.length) run(fabs, { opacity: [0, 1], scale: [0.4, 1] }, { type: "spring", bounce: 0.45, visualDuration: 0.5, delay: stagger(0.12, { startDelay: 0.9, from: "last" }) });

    springOpen(document.getElementById("kp-bot-panel"));
    springOpen(document.getElementById("kp-wa-panel"));
    springOpen(document.getElementById("kp-callfab-panel"));
    springOpen(document.getElementById("kpCookie"), "bottom");

    // Find-a-technician: rows that arrive later (list/map switch) cascade in too.
    var split = document.querySelector("[data-split]");
    if (split) {
      new MutationObserver(function () {
        if (split.getAttribute("data-view-current") === "list") {
          var rows = $$(".kf-row", split).slice(0, MAX_GROUP);
          run(rows, { opacity: [0, 1], y: [12, 0] }, { duration: 0.4, ease: EASE, delay: stagger(0.04) });
        }
      }).observe(split, { attributes: true, attributeFilter: ["data-view-current"] });
    }

    flashMessages(".kp-messages .alert");
    dropdowns();
    shakeFirstError();
  }

  // -------------------------------------------------------------------------
  // Dashboard and client portal
  // -------------------------------------------------------------------------
  function workspace(mainSel) {
    var main = document.querySelector(mainSel) || document.body;
    // Page-in: the header, figures and the first panels settle into place together.
    var first = $$(".d-pagehead, .d-ledger, .d-filters, .alert-warning, .p-card, .p-stat, .d-panel, .d-chart, .row > [class*='col'] > section", main)
      .filter(function (el) { return visible(el) && !claimed(el); });
    var onLoad = first.filter(onScreen).slice(0, MAX_GROUP);
    onLoad.forEach(function (el) { claim(el); el.style.opacity = "0"; });
    release();
    if (onLoad.length) run(onLoad, { opacity: [0, 1], y: [DIST, 0] }, { duration: DUR, ease: EASE, delay: stagger(GAP) });
    first.filter(function (el) { return !claimed(el); }).forEach(function (el) { revealGroup(el, [el]); });

    // Table rows fade in on first view (capped, so big tables stay instant).
    $$("table.table tbody", main).forEach(function (tb) {
      if (onScreen(tb)) return;
      revealGroup(tb, Array.prototype.slice.call(tb.children).slice(0, 20));
    });

    counters(".d-ledger__value, .p-stat__value, .perf-score");
    // Progress and share bars grow from the left.
    $$(".bi-bar__track span, .progress-bar, .d-progress span", main).forEach(function (bar) {
      if (bar.closest("[data-mo-bar]")) return;
      bar.setAttribute("data-mo-bar", "");
      inView(bar, function () {
        bar.style.transformOrigin = "0 50%";
        run(bar, { scaleX: [0, 1] }, { duration: 0.8, ease: EASE, delay: 0.1 });
      }, { amount: 0.5 });
    });

    // Menu badges pop once so new work is noticed.
    var badges = $$(".d-nav .badge, .d-topbar .badge, .p-top .badge").filter(visible);
    if (badges.length) run(badges, { scale: [0.3, 1], opacity: [0, 1] }, { type: "spring", bounce: 0.55, visualDuration: 0.45, delay: stagger(0.04, { startDelay: 0.3 }) });

    pressable(".btn");
    liftable(".p-card--link, .d-report-card, a.d-panel", 3);
    flashMessages(".d-messages .alert, .d-content > .alert, #p-main > .alert");
    dropdowns();
    shakeFirstError();
  }

  function auth() {
    var card = document.querySelector(".d-auth__box");
    var side = document.querySelector(".d-auth__panel .text-white");
    if (side) { side.style.opacity = "0"; }
    release();
    if (card) run(card, { opacity: [0, 1], y: [24, 0], scale: [0.98, 1] }, { duration: 0.6, ease: EASE });
    if (side) run(Array.prototype.slice.call(side.children), { opacity: [0, 1], y: [16, 0] }, { duration: 0.6, ease: EASE, delay: stagger(0.08, { startDelay: 0.15 }) }).finished.then(function () { side.style.opacity = ""; });
    if (side) side.style.opacity = "";
    pressable(".btn");
    shakeFirstError();
  }

  function start() {
    try {
      if (scope === "dash") workspace("#d-main");
      else if (scope === "portal") workspace("#p-main");
      else if (scope === "auth") auth();
      else site();
    } catch (e) {
      // Never leave anything hidden because an animation failed.
      release();
      $$("[style*='opacity: 0']").forEach(clean);
      if (window.console) console.warn("kp-motion:", e);
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
