/* Floating "Call us" button: opens a small menu with phone numbers and the call-back form. */
(function () {
  "use strict";
  var root = document.querySelector("[data-callfab]");
  if (!root) return;
  var panel = root.querySelector(".kp-callfab__panel"), btn = root.querySelector("[data-callfab-toggle]");
  function set(open) {
    if (open) {  // only one floating panel at a time
      var bot = document.getElementById("kp-bot-panel"), wa = document.getElementById("kp-wa-panel");
      if (bot && !bot.hidden) { var bc = document.querySelector("[data-bot-close]"); if (bc) bc.click(); }
      if (wa && !wa.hidden) { wa.hidden = true; var wb = document.querySelector("[data-wa-toggle]"); if (wb) wb.setAttribute("aria-expanded", "false"); }
    }
    panel.hidden = !open;
    root.classList.toggle("is-open", open);
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { var first = panel.querySelector("a"); if (first) first.focus({ preventScroll: true }); }
  }
  btn.addEventListener("click", function () { set(panel.hidden); });
  root.querySelector("[data-callfab-close]").addEventListener("click", function () { set(false); btn.focus(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) { set(false); btn.focus(); } });
  document.addEventListener("click", function (e) { if (!panel.hidden && !root.contains(e.target)) set(false); });
  // when the chat or WhatsApp opens, close this menu
  document.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest("[data-bot-toggle], [data-wa-toggle]") && !panel.hidden) set(false);
  }, true);
})();
