/*
 * Field app: incoming "Request a technician now" offers.
 * While the technician is Available and this page is open it polls every 5 s, reports the phone's position once a
 * minute (so they get the nearest requests), rings and vibrates for a new offer, and shows a countdown with
 * Accept / Decline. Phone alerts (web push) cover the times the page isn't open.
 */
(function () {
  "use strict";
  var box = document.querySelector("[data-fw-offers]");
  if (!box) return;
  var csrf = (box.querySelector("[name=csrfmiddlewaretoken]") || {}).value;
  var list = box.querySelector("[data-fw-list]"), tpl = box.querySelector("[data-fw-tpl]");
  var idle = box.querySelector("[data-fw-idle]"), locNote = box.querySelector("[data-fw-loc]");
  var shown = {}, seen = {}, pos = null, lastSent = 0, audio = null, total = 75;

  // ---- sound: a short two-tone chime made in the browser (no audio file to download) ----
  function chime() {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.28, 0.56].forEach(function (t, i) {
        var o = audio.createOscillator(), g = audio.createGain();
        o.type = "sine"; o.frequency.value = i === 1 ? 1175 : 880;
        g.gain.setValueAtTime(0.0001, audio.currentTime + t);
        g.gain.exponentialRampToValueAtTime(0.35, audio.currentTime + t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + t + 0.24);
        o.connect(g); g.connect(audio.destination); o.start(audio.currentTime + t); o.stop(audio.currentTime + t + 0.26);
      });
    } catch (e) { /* sound not available */ }
    if (navigator.vibrate && navigator.userActivation && navigator.userActivation.hasBeenActive) navigator.vibrate([400, 150, 400, 150, 700]);
  }
  // Browsers only allow sound after the person has touched the page once.
  document.addEventListener("pointerdown", function unlock() {
    try { audio = audio || new (window.AudioContext || window.webkitAudioContext)(); audio.resume(); } catch (e) {}
    document.removeEventListener("pointerdown", unlock);
  });

  // ---- position while Available ----
  if ("geolocation" in navigator && box.dataset.status === "available") {
    navigator.geolocation.watchPosition(function (p) { pos = p; },
      function (err) { if (err.code === 1 && locNote) locNote.textContent = "Location is blocked, so requests are matched to your service areas instead."; },
      { enableHighAccuracy: false, maximumAge: 60000, timeout: 30000 });
  }

  function post(url) {
    return fetch(url, { method: "POST", credentials: "same-origin",
      headers: { "X-CSRFToken": csrf, Accept: "application/json" } }).then(function (r) { return r.json().then(function (d) { d._ok = r.ok; return d; }); });
  }

  function label(sec) { return sec > 120 ? Math.ceil(sec / 60) + "m" : String(sec); }

  function card(o) {
    var el = tpl.content.firstElementChild.cloneNode(true);
    el.dataset.id = o.id;
    el.classList.add("fw-offer--" + o.service_type);
    el.querySelector("[data-service]").textContent = o.service;
    el.querySelector("[data-km]").textContent = o.km.toFixed(1);
    el.querySelector("[data-town]").textContent = o.town;
    el.querySelector("[data-basis]").textContent = o.from_phone ? " · from where you are now" : " · from your service area";
    el.querySelector("[data-problem]").textContent = o.problem;
    if (o.booking) {
      el.classList.add("fw-offer--booking");
      el.querySelector("[data-booking]").hidden = false;
      el.querySelector("[data-slot]").textContent = o.booking;
      el.querySelector("[data-note-now]").hidden = true;
      el.querySelector("[data-note-later]").hidden = false;
    }
    if (o.extra) { var ex = el.querySelector("[data-extra]"); ex.hidden = false; ex.textContent = o.extra; }
    var accept = el.querySelector("[data-accept]"), decline = el.querySelector("[data-decline]");
    accept.addEventListener("click", function () {
      accept.disabled = decline.disabled = true;
      accept.textContent = "Accepting…";
      post(o.accept).then(function (d) {
        if (d.ok) { window.location.href = d.url; return; }
        el.classList.add("is-gone");
        el.querySelector(".fw-offer__note").textContent = d.error || "Someone else took this job.";
        setTimeout(function () { remove(o.id); }, 2500);
      }).catch(function () { accept.disabled = decline.disabled = false; accept.textContent = "Accept"; });
    });
    decline.addEventListener("click", function () {
      accept.disabled = decline.disabled = true;
      post(o.decline).finally(function () { remove(o.id); });
    });
    return el;
  }
  function remove(id) {
    var el = shown[id];
    if (el && el.parentNode) el.parentNode.removeChild(el);
    delete shown[id];
    if (idle && box.dataset.status === "available") idle.hidden = Object.keys(shown).length > 0;
  }
  function render(d) {
    box.dataset.status = d.status;
    var ids = {};
    d.offers.forEach(function (o) {
      ids[o.id] = true;
      if (!shown[o.id]) {
        shown[o.id] = card(o);
        list.appendChild(shown[o.id]);
        if (!seen[o.id]) { seen[o.id] = true; chime(); }
      }
      var el = shown[o.id];
      el.dataset.total = o.total || total;
      el.dataset.left = o.seconds_left;
      el.querySelector("[data-sec]").textContent = label(o.seconds_left);
      el.style.setProperty("--fw-left", Math.max(0, Math.min(1, o.seconds_left / (parseInt(el.dataset.total, 10) || total))));
    });
    Object.keys(shown).forEach(function (id) { if (!ids[id] && !shown[id].classList.contains("is-gone")) remove(id); });
    if (idle) idle.hidden = d.status !== "available" || d.offers.length > 0;
  }
  // smooth local countdown between polls
  setInterval(function () {
    Object.keys(shown).forEach(function (id) {
      var el = shown[id], left = Math.max(0, (parseInt(el.dataset.left, 10) || 0) - 1);
      el.dataset.left = left;
      el.querySelector("[data-sec]").textContent = label(left);
      el.style.setProperty("--fw-left", left / (parseInt(el.dataset.total, 10) || total));
    });
  }, 1000);

  function poll() {
    if (document.hidden) return;
    var body = null, now = Date.now();
    if (pos && box.dataset.status === "available" && now - lastSent > 60000) {
      body = new URLSearchParams({ lat: pos.coords.latitude, lng: pos.coords.longitude });
      lastSent = now;
    }
    fetch(box.dataset.url, { method: body ? "POST" : "GET", body: body, credentials: "same-origin",
      headers: { "X-CSRFToken": csrf, Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.located && locNote) locNote.textContent = "Location on: you'll get the requests closest to you.";
        render(d);
      })
      .catch(function () {});
  }
  setInterval(poll, 5000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  poll();
})();
