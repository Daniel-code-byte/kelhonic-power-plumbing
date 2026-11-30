/*
 * Customer job card: the technician's position and arrival time while they're on the way.
 * Polls every 5 seconds (paused while the tab is hidden), glides the technician's marker to each new position,
 * draws a dashed line to the customer, shows "12 min · arrives about 14:32", and reloads on arrival.
 * Positions are approximate (rounded to about 10 m by the server) and only exist until arrival.
 */
(function () {
  "use strict";
  var box = document.querySelector("[data-live-track]");
  if (!box || !window.L) return;
  var url = box.dataset.liveTrack, mapEl = box.querySelector("[data-live-map]");
  var eta = box.querySelector("[data-live-eta]"), meta = box.querySelector("[data-live-meta]");
  var etaBox = box.querySelector("[data-live-eta-box]"), minEl = box.querySelector("[data-live-min]");
  var minLbl = box.querySelector("[data-live-min-label]"), atEl = box.querySelector("[data-live-at]");
  var map = null, techMk = null, siteMk = null, line = null, timer = null, fitted = false, anim = null, shown = null;
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var T = {
    min: box.dataset.tMin || "about {n} min away", km: box.dataset.tKm || "{km} km by road",
    updated: box.dataset.tUpdated || "Location updated {t}", arrived: box.dataset.tArrived || "Your technician arrived at {t}.",
    paused: box.dataset.tPaused || "Waiting for the technician's phone to share a location…",
    at: box.dataset.tAt || "arrives about {t}", near: box.dataset.tNear || "Almost there",
    tech: box.dataset.tTech || "Technician", you: box.dataset.tYou || "You"
  };
  function fmt(s, o) { return s.replace(/\{(\w+)\}/g, function (_, k) { return o[k]; }); }
  function icon(cls, glyph) {
    return L.divIcon({ className: "kp-live-mk " + cls, html: '<i class="bi bi-' + glyph + '"></i>', iconSize: [38, 38], iconAnchor: [19, 19] });
  }
  function ensureMap(center) {
    if (map) return;
    map = L.map(mapEl, { zoomControl: true, attributionControl: true, scrollWheelZoom: false }).setView(center, 14);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(map);
  }
  // Glide the marker from where it is to the new point over ~1.6 s.
  function glide(to) {
    if (!techMk) return;
    var from = techMk.getLatLng();
    if (reduce || !shown) { techMk.setLatLng(to); shown = to; if (line) line.setLatLngs([to, line.getLatLngs()[1]]); return; }
    if (anim) cancelAnimationFrame(anim);
    var t0 = null, dur = 1600;
    function step(ts) {
      if (t0 === null) t0 = ts;
      var k = Math.min(1, (ts - t0) / dur), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      var p = L.latLng(from.lat + (to[0] - from.lat) * e, from.lng + (to[1] - from.lng) * e);
      techMk.setLatLng(p);
      if (line) line.setLatLngs([p, line.getLatLngs()[1]]);
      if (k < 1) anim = requestAnimationFrame(step);
    }
    anim = requestAnimationFrame(step);
    shown = to;
  }
  function clock(minutes) {
    var d = new Date(Date.now() + minutes * 60000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function tick() {
    if (document.hidden) return;
    fetch(url, { credentials: "same-origin", cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.arrived) {
        clearInterval(timer);
        if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
        window.location.reload();   // the page switches to "has arrived" and the next steps
        return;
      }
      if (!d.live) {
        box.classList.remove("is-live");
        eta.textContent = T.paused;
        if (etaBox) etaBox.hidden = true;
        return;
      }
      box.classList.add("is-live");
      mapEl.hidden = false;
      ensureMap(d.tech);
      if (d.site && !siteMk) siteMk = L.marker(d.site, { icon: icon("kp-live-mk--site", "house-door-fill"), title: T.you, keyboard: false }).addTo(map);
      if (!techMk) {
        techMk = L.marker(d.tech, { icon: icon("kp-live-mk--tech", "truck"), title: T.tech, keyboard: false, zIndexOffset: 500 }).addTo(map);
        if (d.site) line = L.polyline([d.tech, d.site], { color: "#1E6BFF", weight: 3, dashArray: "6 8", opacity: 0.8 }).addTo(map);
        shown = d.tech;
      } else glide(d.tech);
      if (!fitted) { map.fitBounds(L.latLngBounds([d.tech].concat(d.site ? [d.site] : [])).pad(0.35), { maxZoom: 16 }); fitted = true; }
      if (d.eta_min && etaBox) {
        etaBox.hidden = false;
        if (d.eta_min <= 1) { minEl.textContent = T.near; minLbl.textContent = ""; box.classList.add("is-near"); }
        else { minEl.textContent = d.eta_min; minLbl.textContent = minLbl.dataset.min || minLbl.textContent || "min"; minLbl.dataset.min = minLbl.textContent; box.classList.remove("is-near"); }
        atEl.textContent = fmt(T.at, { t: clock(d.eta_min) });
        eta.textContent = "";
      } else eta.textContent = d.eta_min ? fmt(T.min, { n: d.eta_min }) : "";
      meta.textContent = [d.km ? fmt(T.km, { km: d.km }) : "", fmt(T.updated, { t: d.updated })].filter(Boolean).join(" · ");
    }).catch(function () {});
  }
  tick();
  timer = setInterval(tick, 5000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) tick(); });
})();
