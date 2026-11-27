/* Kelhonic Power & Plumbing — public site behaviour (vanilla JS, no framework). */
(function () {
  "use strict";

  // Navbar shadow once the page scrolls.
  var nav = document.querySelector(".kp-nav");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("is-scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  // Hero supply line: measure each path, then draw once.
  var supply = document.querySelector(".kp-supply");
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (supply && !reduced) {
    supply.querySelectorAll("path").forEach(function (p) {
      p.style.setProperty("--len", Math.ceil(p.getTotalLength()));
    });
    requestAnimationFrame(function () { supply.classList.add("is-drawing"); });
  }

  // Client-side file size check (server validates again — this is UX only).
  document.querySelectorAll("input[type=file][data-max-mb]").forEach(function (input) {
    input.addEventListener("change", function () {
      var max = parseFloat(input.dataset.maxMb) * 1024 * 1024;
      var file = input.files && input.files[0];
      var feedback = input.parentElement.querySelector(".js-file-feedback");
      if (!feedback) {
        feedback = document.createElement("div");
        feedback.className = "invalid-feedback js-file-feedback";
        input.insertAdjacentElement("afterend", feedback);
      }
      if (file && file.size > max) {
        input.value = "";
        input.classList.add("is-invalid");
        feedback.textContent = "This file is larger than " + input.dataset.maxMb + " MB. Choose a smaller file.";
      } else {
        input.classList.remove("is-invalid");
        feedback.textContent = "";
      }
    });
  });

  // Prevent double submission; show a loading state on the submit button.
  document.querySelectorAll("form[data-submit-once]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (form.dataset.submitted === "1") { e.preventDefault(); return; }
      if (!form.checkValidity()) {
        e.preventDefault();
        form.classList.add("was-validated");
        var firstInvalid = form.querySelector(":invalid");
        if (firstInvalid) firstInvalid.focus();
        return;
      }
      form.dataset.submitted = "1";
      var btn = form.querySelector("button[type=submit]");
      if (btn) { btn.classList.add("is-loading"); btn.setAttribute("aria-busy", "true"); btn.disabled = true; }
    });
  });

  // Budget currency follows the selected country (user can still change it).
  var country = document.getElementById("id_country");
  var currency = document.getElementById("id_budget_currency");
  if (country && currency) {
    country.addEventListener("change", function () {
      if (currency.dataset.touched) return;
      var map = { KE: "KES", NG: "NGN" };
      if (map[country.value]) currency.value = map[country.value];
    });
    currency.addEventListener("change", function () { currency.dataset.touched = "1"; });
  }

  // Region label follows the selected country (County for Kenya, State for Nigeria).
  var region = document.querySelector("label[for=id_county_state]");
  if (country && region) {
    var base = region.innerHTML;
    country.addEventListener("change", function () {
      var label = { KE: "County", NG: "State" }[country.value];
      region.innerHTML = label ? base.replace(/County or state/i, label) : base;
    });
  }

  // Auto-dismiss success toasts after 6s.
  document.querySelectorAll(".kp-messages .alert-success").forEach(function (el) {
    setTimeout(function () {
      if (window.bootstrap) bootstrap.Alert.getOrCreateInstance(el).close();
    }, 6000);
  });

  // Office maps load from Google only when the visitor asks (privacy: no Google cookies before that).
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-map-load]");
    if (!btn) return;
    var box = btn.closest("[data-map-embed]");
    if (!box) return;
    var f = document.createElement("iframe");
    f.src = box.getAttribute("data-map-embed");
    f.title = box.getAttribute("data-map-title") || "Map";
    f.loading = "lazy";
    f.referrerPolicy = "no-referrer-when-downgrade";
    f.style.border = "0";
    f.setAttribute("allowfullscreen", "");
    box.innerHTML = "";
    box.appendChild(f);
    box.classList.add("is-loaded");
    f.focus();
  });
})();
