/* Registers the service worker, offers "Install app", and manages push subscription. */
(function () {
  "use strict";
  if (!("serviceWorker" in navigator)) return;
  window.addEventListener("load", function () {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
  });

  // Install prompt (Android/desktop Chrome). iOS users use Share → Add to Home Screen.
  var deferred = null;
  var banner = document.querySelector("[data-install-banner]");
  var standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  function dismissed() { try { return Number(localStorage.getItem("kp-install-dismissed") || 0) > Date.now(); } catch (err) { return true; } }
  function showBanner(ios) {
    if (!banner || standalone || dismissed() || window.innerWidth > 900 || location.pathname.indexOf("/dashboard") === 0) return;
    if (ios) { banner.querySelector("[data-install-text]").hidden = true; banner.querySelector("[data-install-ios]").hidden = false; }
    setTimeout(function () { banner.hidden = false; }, 4000);
  }
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    document.querySelectorAll("[data-install-app]").forEach(function (b) { b.hidden = false; });
    showBanner(false);
  });
  if (/iphone|ipad|ipod/i.test(navigator.userAgent) && /safari/i.test(navigator.userAgent) && !/crios|fxios/i.test(navigator.userAgent)) showBanner(true);
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-install-close]") && banner) {
      banner.hidden = true;
      try { localStorage.setItem("kp-install-dismissed", String(Date.now() + 14 * 864e5)); } catch (err) {}
      return;
    }
    var b = e.target.closest("[data-install-app]");
    if (!b || !deferred) return;
    deferred.prompt();
    deferred.userChoice.finally(function () {
      deferred = null;
      document.querySelectorAll("[data-install-app]").forEach(function (x) { x.hidden = true; });
      if (banner) banner.hidden = true;
    });
  });

  // Push notifications (signed-in staff and clients).
  function b64ToUint8(base64) {
    var pad = "=".repeat((4 - (base64.length % 4)) % 4);
    var raw = atob((base64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }
  function csrf() {
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }
  var btn = document.querySelector("[data-push-toggle]");
  if (!btn || !("PushManager" in window)) return;
  var status = document.querySelector("[data-push-status]");
  function say(t) { if (status) status.textContent = t; }

  fetch("/push/config/", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (cfg) {
    if (!cfg.enabled) { say("Push notifications are not configured on this server yet."); btn.disabled = true; return; }
    navigator.serviceWorker.ready.then(function (reg) {
      reg.pushManager.getSubscription().then(function (sub) {
        btn.hidden = false;
        btn.textContent = sub ? "Turn off notifications on this device" : "Turn on notifications on this device";
        btn.onclick = function () {
          if (sub) {
            fetch("/push/unsubscribe/", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf(), "Content-Type": "application/json" },
              body: JSON.stringify({ endpoint: sub.endpoint }) }).then(function () { return sub.unsubscribe(); })
              .then(function () { sub = null; btn.textContent = "Turn on notifications on this device"; say("Notifications are off on this device."); });
            return;
          }
          Notification.requestPermission().then(function (perm) {
            if (perm !== "granted") { say("Notifications are blocked in your browser settings."); return; }
            reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToUint8(cfg.publicKey) }).then(function (s) {
              return fetch("/push/subscribe/", { method: "POST", credentials: "same-origin",
                headers: { "X-CSRFToken": csrf(), "Content-Type": "application/json" }, body: JSON.stringify(s.toJSON()) })
                .then(function () { sub = s; btn.textContent = "Turn off notifications on this device"; say("Notifications are on for this device."); });
            }).catch(function () { say("This browser could not enable notifications."); });
          });
        };
      });
    });
  }).catch(function () {});
})();
