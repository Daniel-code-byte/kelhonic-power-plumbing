/* Kelhonic dashboard behaviour — vanilla JS. */
(function () {
  "use strict";

  // Responsive sidebar
  var body = document.body;
  document.querySelectorAll("[data-d-nav-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var open = body.classList.toggle("d-nav-open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  });
  var backdrop = document.querySelector(".d-backdrop");
  if (backdrop) backdrop.addEventListener("click", function () { body.classList.remove("d-nav-open"); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") body.classList.remove("d-nav-open"); });

  // Confirmation dialog for destructive / state-changing POST forms.
  var modalEl = document.getElementById("dConfirm");
  if (modalEl && window.bootstrap) {
    var modal = new bootstrap.Modal(modalEl);
    var pending = null;
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (e) {
        if (form.dataset.confirmed === "1") return;
        e.preventDefault();
        pending = form;
        modalEl.querySelector("[data-confirm-title]").textContent = form.dataset.confirmTitle || "Please confirm";
        modalEl.querySelector("[data-confirm-body]").textContent = form.dataset.confirm;
        var ok = modalEl.querySelector("[data-confirm-ok]");
        ok.textContent = form.dataset.confirmButton || "Confirm";
        ok.className = "btn " + (form.dataset.confirmDanger ? "btn-danger" : "btn-d-primary");
        modal.show();
      });
    });
    modalEl.querySelector("[data-confirm-ok]").addEventListener("click", function () {
      if (!pending) return;
      pending.dataset.confirmed = "1";
      modal.hide();
      pending.requestSubmit ? pending.requestSubmit() : pending.submit();
    });
  }

  // Loading state + double-submit protection
  document.querySelectorAll("form[data-submit-once]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (form.dataset.submitted === "1") { e.preventDefault(); return; }
      form.dataset.submitted = "1";
      var btn = form.querySelector("button[type=submit]");
      if (btn) {
        btn.disabled = true;
        btn.insertAdjacentHTML("afterbegin", '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>');
      }
    });
  });

  // Auto-submit filter selects
  document.querySelectorAll("form[data-auto-filter] select, form[data-auto-filter] input[type=date]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Auto-dismiss success messages
  document.querySelectorAll(".d-messages .alert-success").forEach(function (el) {
    setTimeout(function () { if (window.bootstrap) bootstrap.Alert.getOrCreateInstance(el).close(); }, 5000);
  });
})();

/* Open a modal on load when the server asks for it (e.g. receipt form with errors), and print buttons. */
(function () {
  document.querySelectorAll(".modal[data-show-modal]").forEach(function (el) {
    if (window.bootstrap) bootstrap.Modal.getOrCreateInstance(el).show();
  });
  document.querySelectorAll("[data-print]").forEach(function (b) { b.addEventListener("click", function () { window.print(); }); });
})();
