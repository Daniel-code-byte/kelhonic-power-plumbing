/* WhatsApp quick-reply panel. Without JS the button opens WhatsApp directly. */
(function () {
  var root = document.querySelector("[data-wa]");
  if (!root) return;
  var panel = root.querySelector(".kp-wa__panel"), btn = root.querySelector("[data-wa-toggle]");
  function set(open) {
    if (open) { var bp = document.getElementById("kp-bot-panel"); if (bp && !bp.hidden) { var bc = document.querySelector("[data-bot-close]"); if (bc) bc.click(); } }
    panel.hidden = !open; btn.setAttribute("aria-expanded", open ? "true" : "false"); if (open) { var f = panel.querySelector(".kp-wa__opt"); if (f) f.focus(); } }
  btn.addEventListener("click", function (e) { e.preventDefault(); set(panel.hidden); });
  root.querySelector("[data-wa-close]").addEventListener("click", function () { set(false); btn.focus(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) { set(false); btn.focus(); } });
  document.addEventListener("click", function (e) { if (!panel.hidden && !root.contains(e.target)) set(false); });
})();
