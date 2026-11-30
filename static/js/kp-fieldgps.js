/*
 * Technician job page: "On my way" live sharing and "I've arrived" check-in.
 * Sharing runs only while this page is open and stops at arrival. Positions are
 * sent at most every 10 seconds; only the latest is stored by the server.
 */
(function () {
  "use strict";
  var csrf = (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value;

  // ---- check-in: fill the form with the phone's location, then submit ----
  document.querySelectorAll("form[data-checkin]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (form.dataset.located === "1") return;
      e.preventDefault();
      var btn = form.querySelector("button[type=submit]"), label = btn && btn.querySelector(".btn-label");
      if (btn) btn.disabled = true;
      if (label) label.textContent = form.dataset.locatingLabel || "Getting your location…";
      var done = function (pos) {
        if (pos) {
          form.querySelector("[name=lat]").value = pos.coords.latitude;
          form.querySelector("[name=lng]").value = pos.coords.longitude;
          form.querySelector("[name=acc]").value = Math.round(pos.coords.accuracy || 0);
        }
        form.dataset.located = "1";
        form.submit();
      };
      if (!("geolocation" in navigator)) return done(null);
      navigator.geolocation.getCurrentPosition(done, function () { done(null); },
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
    });
  });

  // ---- live sharing while on the way ----
  var live = document.querySelector("[data-live-share]");
  if (!live || !("geolocation" in navigator)) return;
  var url = live.dataset.liveShare, status = live.querySelector("[data-live-status]"), last = 0, watch = null, lock = null;
  function say(t) { if (status) status.textContent = t; }
  function send(pos) {
    var now = Date.now();
    if (now - last < 10000) return;
    last = now;
    var body = new URLSearchParams({ lat: pos.coords.latitude, lng: pos.coords.longitude, acc: Math.round(pos.coords.accuracy || 0) });
    fetch(url, { method: "POST", body: body, headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.stop) { stop(); say(live.dataset.stoppedLabel || "Sharing stopped."); return; }
        say((live.dataset.sharingLabel || "Sharing your location · last sent") + " " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
      })
      .catch(function () { say(live.dataset.retryLabel || "No connection. Will retry."); });
  }
  function stop() {
    if (watch !== null) navigator.geolocation.clearWatch(watch);
    watch = null;
    if (lock && lock.release) lock.release().catch(function () {});
  }
  watch = navigator.geolocation.watchPosition(send, function (err) {
    say(err.code === 1 ? (live.dataset.deniedLabel || "Location is blocked. Allow it in your browser to share your journey.")
                       : (live.dataset.waitLabel || "Waiting for GPS…"));
  }, { enableHighAccuracy: true, maximumAge: 15000, timeout: 30000 });
  // Keep the screen on while travelling, where supported.
  if ("wakeLock" in navigator) navigator.wakeLock.request("screen").then(function (l) { lock = l; }).catch(function () {});
  window.addEventListener("pagehide", stop);
})();
