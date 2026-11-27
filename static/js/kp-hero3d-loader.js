/*
 * Decides whether this visitor gets the 3D hero, and loads it only after the page has finished loading.
 *
 * Skipped (the normal hero photo stays) when any of these is true:
 *   - the device asks for reduced motion, or the visitor turned on Data Saver
 *   - the connection is slow (2G/3G) or the screen is narrower than 992 px (phones and portrait tablets)
 *   - the device reports under 4 GB of memory or fewer than 4 processor cores
 *   - WebGL 2 is not available
 * Visitors can also switch it off for themselves: localStorage "kp-3d" = "off" (or ?hero3d=off).
 * The 3D script itself also gives up on software-only graphics and slows itself down on weak GPUs.
 */
(function () {
  "use strict";
  var hero = document.querySelector(".kp-hero[data-hero3d]");
  if (!hero) return;
  var q = location.search, force = /[?&]hero3d=force\b/.test(q);
  function no(why) { if (/[?&]hero3d=(debug|force)\b/.test(q) && window.console) console.info("[hero3d] skipped:", why); return true; }

  function skip() {
    if (force) return false;
    if (/[?&]hero3d=off\b/.test(q)) return no("turned off in the address");
    try { if (localStorage.getItem("kp-3d") === "off") return no("turned off by the visitor"); } catch (e) { /* private mode */ }
    if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return no("reduced motion");
    if (window.innerWidth < 992) return no("small screen");
    var c = navigator.connection;
    if (c && (c.saveData || /(^|-)(2g|3g)$/.test(c.effectiveType || ""))) return no("data saver or slow connection");
    if (navigator.deviceMemory && navigator.deviceMemory < 4) return no("low memory");
    if (navigator.hardwareConcurrency && navigator.hardwareConcurrency < 4) return no("few CPU cores");
    try {
      var cv = document.createElement("canvas");
      if (!cv.getContext("webgl2")) return no("no WebGL 2");
    } catch (e) { return no("no WebGL 2"); }
    return false;
  }
  if (skip()) return;

  function load() {
    var s = document.createElement("script");
    s.src = hero.getAttribute("data-hero3d");
    s.async = true;
    document.body.appendChild(s);
  }
  function whenIdle() {
    if ("requestIdleCallback" in window) requestIdleCallback(load, { timeout: 2500 }); else setTimeout(load, 600);
  }
  if (document.readyState === "complete") whenIdle(); else window.addEventListener("load", whenIdle, { once: true });
})();
