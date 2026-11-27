/*
 * Technician offline mode (page side).
 *  - stamps every job action with a unique ID and the time it happened (the server uses them to avoid
 *    duplicates and to record the real time when the action is sent later);
 *  - shows a bar when there's no signal and lists actions saved on this phone;
 *  - asks the service worker to send saved actions when the phone is back online;
 *  - clears saved page copies when the technician signs out.
 * The queue itself lives in the service worker (templates/pwa/sw.js).
 */
(function () {
  "use strict";
  if (!("serviceWorker" in navigator)) return;
  var body = document.body, user = body.getAttribute("data-kp-user") || "";
  var bar = document.querySelector("[data-offline-bar]");

  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value || "";
  }
  function uid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "x" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }
  function post(msg) {
    var sw = navigator.serviceWorker.controller;
    if (sw) sw.postMessage(msg);
  }

  // Every technician job action carries an ID and the time it happened (also for programmatic form.submit()).
  document.addEventListener("formdata", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("[data-offline-form]")) return;
    if (!e.formData.get("offline_id")) e.formData.set("offline_id", uid());
    e.formData.set("client_time", new Date().toISOString());
  });

  // Sign out: forget saved copies of this person's pages.
  document.querySelectorAll('form[action$="/dashboard/logout/"]').forEach(function (f) {
    f.addEventListener("submit", function (e) {
      var pending = Number(bar && bar.getAttribute("data-pending") || 0);
      if (pending && !window.confirm(pending + " saved action(s) haven't been sent yet. They stay on this phone and are sent " +
                                     "the next time you sign in with signal. Sign out anyway?")) { e.preventDefault(); return; }
      post({ type: "kp-logout" });
    });
  });

  // ---- status bar ----
  function fmt(iso) {
    try { return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); } catch (e) { return ""; }
  }
  // One-time actions already waiting on this phone can't be tapped again (the server would refuse the duplicate).
  function lockQueued(items) {
    var waiting = {};
    items.forEach(function (i) { if (i.status === "pending" && i.job === location.pathname) waiting[i.action] = true; });
    ["arrive", "start", "complete"].forEach(function (action) {
      var input = document.querySelector('form[data-offline-form] input[name="action"][value="' + action + '"]');
      var btn = input && input.form.querySelector("button[type=submit]");
      if (!btn) return;
      if (waiting[action]) {
        if (!btn.dataset.originalHtml) btn.dataset.originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<i class="bi bi-cloud-check" aria-hidden="true"></i> Saved on this phone, sends when online';
      } else if (btn.dataset.originalHtml) {
        btn.disabled = false;
        btn.innerHTML = btn.dataset.originalHtml;
        delete btn.dataset.originalHtml;
      }
    });
  }
  function render(items) {
    lockQueued(items);
    if (!bar) return;
    var offline = navigator.onLine === false;
    var pending = items.filter(function (i) { return i.status === "pending"; });
    var problems = items.filter(function (i) { return i.status !== "pending"; });
    bar.setAttribute("data-pending", String(pending.length));
    var html = "";
    if (offline) html += '<p class="kp-offline__title"><i class="bi bi-wifi-off" aria-hidden="true"></i> No signal. Keep working: ' +
      "check-ins, updates and completions are saved on this phone and sent when you're back online.</p>";
    if (pending.length) html += '<p class="kp-offline__count"><i class="bi bi-cloud-arrow-up" aria-hidden="true"></i> ' +
      pending.length + " saved action" + (pending.length === 1 ? "" : "s") + " waiting to send" +
      (offline ? "." : '… <button type="button" class="btn btn-sm btn-link p-0 align-baseline" data-offline-send>Send now</button>') + "</p>";
    if (pending.length || problems.length) {
      html += '<ul class="kp-offline__list">';
      items.forEach(function (i) {
        html += "<li><span>" + esc(i.label) + " · " + fmt(i.created) + "</span>";
        if (i.status === "failed") html += ' <span class="kp-offline__err">Not accepted: ' + esc(i.error) +
          '</span> <button type="button" class="btn btn-sm btn-link p-0" data-offline-dismiss="' + esc(i.id) + '">Dismiss</button>';
        if (i.status === "login") html += ' <span class="kp-offline__err">' + esc(i.error) + "</span>";
        html += "</li>";
      });
      html += "</ul>";
    }
    if (problems.some(function (i) { return i.status === "login"; })) {
      html += '<p class="mb-0"><button type="button" class="btn btn-sm btn-light" data-offline-retry>Send saved actions</button></p>';
    }
    bar.innerHTML = html;
    bar.hidden = !html;
  }
  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; });
  }
  var lastItems = [];
  navigator.serviceWorker.addEventListener("message", function (e) {
    if (e.data && e.data.type === "kp-queue") {
      var sentSome = lastItems.some(function (old) { return old.status === "pending" && !e.data.items.some(function (n) { return n.id === old.id; }); });
      lastItems = e.data.items;
      render(lastItems);
      if (sentSome && !lastItems.some(function (i) { return i.status === "pending"; }) && bar) {
        bar.hidden = false;
        bar.innerHTML = '<p class="kp-offline__ok mb-0"><i class="bi bi-check2-circle" aria-hidden="true"></i> Saved actions sent. ' +
          '<a href="' + location.pathname + '">Refresh</a> to see them.</p>';
      }
    }
  });
  if (bar) bar.addEventListener("click", function (e) {
    if (e.target.closest("[data-offline-send]")) post({ type: "kp-replay", csrf: csrf() });
    var d = e.target.closest("[data-offline-dismiss]");
    if (d) post({ type: "kp-dismiss", id: d.getAttribute("data-offline-dismiss") });
    if (e.target.closest("[data-offline-retry]")) post({ type: "kp-retry-login", csrf: csrf() });
  });

  window.addEventListener("online", function () { render(lastItems); post({ type: "kp-replay", csrf: csrf() }); });
  window.addEventListener("offline", function () { render(lastItems); });

  function hello() { post({ type: "kp-hello", user: user, csrf: csrf() }); }
  if (navigator.serviceWorker.controller) hello();
  navigator.serviceWorker.addEventListener("controllerchange", hello);
  render([]);
  // Keep trying while something is waiting (Background Sync isn't available on every phone).
  setInterval(function () {
    if (navigator.onLine !== false && lastItems.some(function (i) { return i.status === "pending"; })) post({ type: "kp-replay", csrf: csrf() });
  }, 30000);
})();
