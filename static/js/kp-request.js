/*
 * "Request a technician now".
 *   Form page:   "Use my location" or tap the map to drop a pin (fills the hidden lat/lng fields).
 *   Status page: polls every 4 s while searching, shows who is being asked and the countdown,
 *                offers phone alerts, and opens the live job card the moment a technician accepts.
 */
(function () {
  "use strict";
  var csrf = (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value;
  function fmt(t, vars) { return String(t || "").replace(/%\((\w+)\)s/g, function (_, k) { return vars[k]; }); }

  // ------------------------------------------------------------------ form
  var mapEl = document.querySelector("[data-kr-map]");
  if (mapEl) {
    var form = mapEl.closest("form");
    var lat = form.querySelector("[name=lat]"), lng = form.querySelector("[name=lng]"), acc = form.querySelector("[name=acc]");
    var status = form.querySelector("[data-kr-geo-status]"), geoBtn = form.querySelector("[data-kr-geo]");
    var geoLabel = form.querySelector("[data-kr-geo-label]");
    var map = null, marker = null, ring = null;
    function say(t) { if (status) status.textContent = t; }

    function loadLeaflet(cb) {
      if (window.L) return cb();
      var s = document.createElement("script");
      s.src = mapEl.dataset.leafletJs;
      s.onload = cb;
      document.head.appendChild(s);
    }
    function setPoint(ll, accuracy) {
      lat.value = ll.lat.toFixed(6); lng.value = ll.lng.toFixed(6); acc.value = accuracy ? Math.round(accuracy) : "";
      if (!marker) {
        // Full image addresses: Leaflet's default icon guesses its folder from the CSS and doubles hashed paths.
        var pin = L.icon({ iconUrl: mapEl.dataset.leafletIcon, iconRetinaUrl: mapEl.dataset.leafletIcon2x, shadowUrl: mapEl.dataset.leafletShadow,
                           iconSize: [25, 41], iconAnchor: [12, 41], shadowSize: [41, 41] });
        marker = L.marker(ll, { icon: pin, draggable: true, keyboard: true, title: "Your location" }).addTo(map);
        marker.on("dragend", function () { setPoint(marker.getLatLng()); say(mapEl.dataset.msgSet); });
      } else marker.setLatLng(ll);
      if (ring) { map.removeLayer(ring); ring = null; }
      if (accuracy && accuracy < 2000) ring = L.circle(ll, { radius: accuracy, weight: 1, color: "#1E6BFF", fillOpacity: 0.08 }).addTo(map);
      mapEl.classList.add("has-pin");
    }
    loadLeaflet(function () {
      var start = lat.value && lng.value ? [parseFloat(lat.value), parseFloat(lng.value)] : [0.6, 37.5];
      map = L.map(mapEl, { scrollWheelZoom: false }).setView(start, lat.value ? 16 : 6);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
      if (lat.value && lng.value) setPoint(L.latLng(start[0], start[1]));
      map.on("click", function (e) { setPoint(e.latlng); say(mapEl.dataset.msgSet); });
    });

    function locate() {
      if (!("geolocation" in navigator)) { say(mapEl.dataset.msgDenied); return; }
      geoBtn.setAttribute("aria-busy", "true"); say(mapEl.dataset.msgWait);
      navigator.geolocation.getCurrentPosition(function (pos) {
        geoBtn.removeAttribute("aria-busy");
        loadLeaflet(function () {
          var ll = L.latLng(pos.coords.latitude, pos.coords.longitude);
          var wait = function () { if (!map) return setTimeout(wait, 50); setPoint(ll, pos.coords.accuracy); map.setView(ll, 17); };
          wait();
          say(mapEl.dataset.msgFound);
        });
      }, function () { geoBtn.removeAttribute("aria-busy"); say(mapEl.dataset.msgDenied); },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
    }
    if (geoBtn) geoBtn.addEventListener("click", locate);
    // Ask straight away on phones that already allowed it, so most people never touch the map.
    if (!lat.value && navigator.permissions && navigator.permissions.query) {
      navigator.permissions.query({ name: "geolocation" }).then(function (p) { if (p.state === "granted") locate(); }).catch(function () {});
    }
  }

  // ------------------------------------------------------------------ status page
  var box = document.querySelector("[data-kr-status]");
  if (box && box.dataset.status === "searching") statusPage(box);
  alerts();

  function statusPage(box) {
  var line = box.querySelector("[data-kr-line]"), roundEl = box.querySelector("[data-kr-round]"), leftEl = box.querySelector("[data-kr-left]");
  var left = 0, timer = null, polling = null, lastRound = null;

  function tick() {
    if (left > 0) left -= 1;
    if (leftEl) leftEl.textContent = fmt(box.dataset.msgLeft, { s: left });
  }
  function render(d) {
    if (d.status !== "searching") {
      clearInterval(polling); clearInterval(timer);
      if (d.status === "accepted" && d.job_card) {
        if (line) line.textContent = fmt(box.dataset.msgAccepted, { name: d.technician });
        if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
        window.location.href = d.job_card;
      } else window.location.reload();
      return;
    }
    if (line) {
      line.textContent = d.asking > 1 ? fmt(box.dataset.msgAsking, { n: d.asking })
                       : d.asking === 1 ? box.dataset.msgAsking1 : box.dataset.msgWider;
    }
    if (roundEl) roundEl.textContent = fmt(box.dataset.msgRound, { r: d.round, t: d.rounds });
    if (lastRound !== null && d.round !== lastRound) box.classList.add("is-wider");
    lastRound = d.round;
    left = d.seconds_left;
    tick();
  }
  function poll() {
    if (document.hidden) return;
    fetch(box.dataset.poll, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(render)
      .catch(function () { if (line) line.textContent = box.dataset.msgOffline; });
  }
  polling = setInterval(poll, 4000);
  timer = setInterval(tick, 1000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  poll();
  }

  // ---- phone alerts (web push) for one request; no account needed ----
  function alerts() {
    var holder = document.querySelector("[data-kr-push]");
    if (!holder) return;
    var btn = holder.querySelector("[data-kr-alerts]"), key = holder.dataset.pushKey;
    if (!btn || !key || !("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return;
    if (Notification.permission === "denied") return;
    function b64(s) {
      var pad = "=".repeat((4 - (s.length % 4)) % 4), raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
      var out = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
      return out;
    }
    function subscribe() {
      return navigator.serviceWorker.register("/sw.js", { scope: "/" })
        .then(function () { return navigator.serviceWorker.ready; })
        .then(function (reg) {
          return reg.pushManager.getSubscription().then(function (s) {
            return s || reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(key) });
          });
        })
        .then(function (sub) {
          return fetch(holder.dataset.pushUrl, { method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(sub) });
        });
    }
    // Already allowed on this phone: link this request silently.
    if (Notification.permission === "granted") { subscribe().catch(function () {}); return; }
    btn.hidden = false;
    btn.addEventListener("click", function () {
      btn.disabled = true;
      Notification.requestPermission().then(function (p) {
        if (p !== "granted") { btn.hidden = true; return; }
        return subscribe().then(function () {
          btn.classList.add("is-on");
          var label = btn.querySelector("span");
          if (label) label.textContent = holder.dataset.msgOn || "Alerts on";
        });
      }).catch(function () { btn.disabled = false; });
    });
  }
})();
