/* Find a Technician: location picking, list/map views and call tracking. Works without JS via the plain form. */
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  var form = document.getElementById("kf-form");

  // --- Call taps: tel: links can't be redirected, so send a beacon -----------
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-track]");
    if (a && navigator.sendBeacon) { try { navigator.sendBeacon(a.getAttribute("data-track")); } catch (err) {} }
  });

  if (!form) return;
  var places = {};
  try { places = JSON.parse(document.getElementById("kf-places").textContent); } catch (err) {}
  var regionSel = form.querySelector("[data-region]"), townSel = form.querySelector("[data-town]");
  var q = form.querySelector("#kf-q"), lat = form.querySelector("[data-lat]"), lng = form.querySelector("[data-lng]");
  var dl = document.getElementById("kf-towns");

  function clearCoords() { lat.value = ""; lng.value = ""; }
  function country() { var c = form.querySelector("[data-country]:checked"); return c ? c.value : "KE"; }
  function fill(sel, items, placeholder) {
    sel.innerHTML = "";
    var o = document.createElement("option"); o.value = ""; o.textContent = placeholder; sel.appendChild(o);
    (items || []).forEach(function (it) { var op = document.createElement("option"); op.value = it.id; op.textContent = it.name; sel.appendChild(op); });
  }
  function fillDatalist() {
    if (!dl) return;
    dl.innerHTML = "";
    (places.regions[country()] || []).forEach(function (r) {
      (places.towns[r.id] || []).forEach(function (t) { var o = document.createElement("option"); o.value = t.name; o.label = r.name; dl.appendChild(o); });
    });
  }
  var regionPh = regionSel.options[0].textContent, townPh = townSel.options[0].textContent;
  var phNG = regionSel.dataset.phNg, phKE = regionSel.dataset.phKe;
  fillDatalist();

  form.querySelectorAll("[data-country]").forEach(function (r) {
    r.addEventListener("change", function () {
      clearCoords(); q.value = "";
      regionPh = (country() === "NG" ? phNG : phKE) || regionPh;
      fill(regionSel, places.regions[country()], regionPh);
      fill(townSel, [], townPh); townSel.disabled = true; fillDatalist();
    });
  });
  regionSel.addEventListener("change", function () {
    clearCoords(); q.value = "";
    fill(townSel, places.towns[regionSel.value], townPh);
    townSel.disabled = !regionSel.value;
    if (regionSel.value) form.requestSubmit ? form.requestSubmit() : form.submit();
  });
  townSel.addEventListener("change", function () { clearCoords(); q.value = ""; if (townSel.value) form.requestSubmit ? form.requestSubmit() : form.submit(); });
  q.addEventListener("input", function () { clearCoords(); regionSel.value = ""; townSel.value = ""; });
  form.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { form.requestSubmit ? form.requestSubmit() : form.submit(); });
  });
  form.addEventListener("submit", function () {
    // Send only what's meaningful so links stay short and shareable.
    [lat, lng, q, regionSel, townSel].forEach(function (el) { if (!el.value) el.disabled = true; });
  });

  // --- GPS -----------------------------------------------------------------
  var geo = form.querySelector("[data-geo]");
  if (geo && "geolocation" in navigator) {
    geo.hidden = false;
    var label = geo.querySelector("[data-geo-label]"), orig = label.textContent;
    geo.addEventListener("click", function () {
      geo.setAttribute("aria-busy", "true"); label.textContent = "…";
      navigator.geolocation.getCurrentPosition(function (pos) {
        lat.value = pos.coords.latitude.toFixed(4); lng.value = pos.coords.longitude.toFixed(4);
        regionSel.value = ""; townSel.value = ""; q.value = "";
        if (!form.querySelector("[name=trade]:checked")) { var first = form.querySelector("[name=trade]"); if (first) first.checked = true; }
        form.requestSubmit ? form.requestSubmit() : form.submit();
      }, function () {
        geo.removeAttribute("aria-busy"); label.textContent = orig;
        regionSel.focus();
      }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
    });
  }

  // --- List / map ----------------------------------------------------------
  var split = document.querySelector("[data-split]");
  var map = null;
  function initMap() {
    if (map || !window.L) return;
    var el = document.getElementById("kf-map");
    var pts = [], center = null;
    try { pts = JSON.parse(document.getElementById("kf-points").textContent) || []; center = JSON.parse(document.getElementById("kf-center").textContent); } catch (err) {}
    map = L.map(el, { scrollWheelZoom: false, zoomControl: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
    var bounds = [];
    pts.forEach(function (p) {
      var icon = p.trade === "plumber" ? "droplet-fill" : (p.trade === "both" ? "tools" : "lightning-charge-fill");
      var mk = L.marker([p.lat, p.lng], { icon: L.divIcon({ className: "", iconSize: [34, 34], iconAnchor: [17, 34], popupAnchor: [0, -30],
        html: '<span class="kf-pin kf-pin--' + p.trade + ' kf-pin--' + p.status + '"><i class="bi bi-' + icon + '"></i></span>' }), title: p.name });
      var box = document.createElement("div"); box.className = "kf-pop";
      var s = document.createElement("strong"); s.textContent = p.name; box.appendChild(s);
      var m = document.createElement("span"); m.textContent = (el.dataset["label" + p.status.charAt(0).toUpperCase() + p.status.slice(1)] || p.status) + " · " + p.town +
        (p.distance !== null ? " · " + p.distance + " " + (el.dataset.labelAway || "km") : ""); box.appendChild(m);
      box.appendChild(document.createElement("br"));
      var a = document.createElement("a"); a.href = p.url; a.textContent = el.dataset.labelProfile || "View profile"; box.appendChild(a);
      mk.bindPopup(box).addTo(map); bounds.push([p.lat, p.lng]);
    });
    if (center) {
      L.marker(center, { icon: L.divIcon({ className: "", iconSize: [18, 18], html: '<span class="kf-you"></span>' }), title: el.dataset.labelYou, interactive: false }).addTo(map);
      bounds.push(center);
    }
    if (bounds.length > 1) map.fitBounds(bounds, { padding: [40, 40], maxZoom: 13 });
    else map.setView(bounds[0] || [-1.2864, 36.8172], 12);
  }
  if (split) {
    var mq = window.matchMedia("(min-width: 992px)");
    var start = function () { if (window.L) initMap(); else window.addEventListener("load", initMap); };
    if (mq.matches) start();
    document.querySelectorAll("[data-view]").forEach(function (b) {
      b.addEventListener("click", function () {
        split.setAttribute("data-view-current", b.dataset.view);
        document.querySelectorAll("[data-view]").forEach(function (x) { x.setAttribute("aria-selected", x === b ? "true" : "false"); });
        if (b.dataset.view === "map") { start(); setTimeout(function () { if (map) map.invalidateSize(); }, 50); }
      });
    });
    if (mq.addEventListener) mq.addEventListener("change", function (e) { if (e.matches) { start(); setTimeout(function () { if (map) map.invalidateSize(); }, 50); } });
  }
})();
