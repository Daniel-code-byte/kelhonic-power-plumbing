/* Light/dark theme toggle. The initial theme is set by an inline script in <head>. */
(function () {
  var root = document.documentElement;
  function apply(t) {
    root.setAttribute("data-theme", t);
    root.setAttribute("data-bs-theme", t);
    document.querySelectorAll("[data-theme-toggle]").forEach(function (b) {
      b.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
      var i = b.querySelector(".bi"); if (i) i.className = "bi " + (t === "dark" ? "bi-sun" : "bi-moon-stars");
      var l = b.querySelector("[data-theme-label]"); if (l) l.textContent = t === "dark" ? b.dataset.lightLabel : b.dataset.darkLabel;
    });
    var m = document.querySelector('meta[name="theme-color"]'); if (m) m.content = t === "dark" ? "#0A1628" : "#102B50";
  }
  apply(root.getAttribute("data-theme") || "light");
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-theme-toggle]"); if (!b) return;
    var t = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem("kp-theme", t); } catch (err) {}
    apply(t);
  });
  if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var onChange = function (ev) { var saved = null; try { saved = localStorage.getItem("kp-theme"); } catch (err) {} if (!saved) apply(ev.matches ? "dark" : "light"); };
    if (mq.addEventListener) mq.addEventListener("change", onChange);
  }
})();
