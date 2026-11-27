/*
 * Customer job card: shows the technician's approximate position and an
 * estimated arrival time while they are on the way. Polls every 15 seconds and
 * stops once they arrive.
 */
(function () {
  "use strict";
  var box = document.querySelector("[data-live-track]");
  if (!box || !window.L) return;
  var url = box.dataset.liveTrack, mapEl = box.querySelector("[data-live-map]");
  var eta = box.querySelector("[data-live-eta]"), meta = box.querySelector("[data-live-meta]");
  var map = null, techMk = null, siteMk = null, timer = null, fitted = false;
  var T = {
    min: box.dataset.tMin || "about {n} min away", km: box.dataset.tKm || "{km} km by road",
    updated: box.dataset.tUpdated || "Location updated {t}", arrived: box.dataset.tArrived || "Your technician arrived at {t}.",
    paused: box.dataset.tPaused || "Waiting for the technician's phone to share a location…"
  };
  function fmt(s, o) { return s.replace(/\{(\w+)\}/g, function (_, k) { return o[k]; }); }
  function icon(cls, glyph) {
    return L.divIcon({ className: "kp-live-mk " + cls, html: '<i class="bi bi-' + glyph + '"></i>', iconSize: [34, 34], iconAnchor: [17, 17] });
  }
  function ensureMap(center) {
    if (map) return;
    map = L.map(mapEl, { zoomControl: true, attributionControl: true, scrollWheelZoom: false }).setView(center, 13);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(map);
  }
  function tick() {
    fetch(url, { credentials: "same-origin", cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.arrived) {
        box.classList.add("is-arrived");
        eta.textContent = fmt(T.arrived, { t: d.arrived_at });
        meta.textContent = "";
        if (map) { map.remove(); map = null; }
        mapEl.hidden = true;
        clearInterval(timer);
        return;
      }
      if (!d.live) { box.classList.remove("is-live"); eta.textContent = T.paused; return; }
      box.classList.add("is-live");
      mapEl.hidden = false;
      ensureMap(d.tech);
      if (!techMk) techMk = L.marker(d.tech, { icon: icon("kp-live-mk--tech", "truck"), title: "Technician" }).addTo(map);
      else techMk.setLatLng(d.tech);
      if (d.site && !siteMk) siteMk = L.marker(d.site, { icon: icon("kp-live-mk--site", "house-door-fill"), title: "Site" }).addTo(map);
      if (!fitted) { map.fitBounds(L.latLngBounds([d.tech].concat(d.site ? [d.site] : [])).pad(0.35), { maxZoom: 15 }); fitted = true; }
      eta.textContent = d.eta_min ? fmt(T.min, { n: d.eta_min }) : "";
      meta.textContent = [d.km ? fmt(T.km, { km: d.km }) : "", fmt(T.updated, { t: d.updated })].filter(Boolean).join(" · ");
    }).catch(function () {});
  }
  tick();
  timer = setInterval(tick, 15000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) tick(); });
})();
