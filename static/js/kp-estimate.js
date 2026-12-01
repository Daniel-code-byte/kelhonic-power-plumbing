/*
 * Request form: "Now" or "Book for later", typical prices for the chosen trade, and any night/Sunday rate.
 * Data comes from the JSON block #kr-estimates written by the server (guides per country, rates per time slot).
 */
(function () {
  "use strict";
  var form = document.querySelector("[data-kr-form]");
  var dataEl = document.getElementById("kr-estimates");
  if (!form || !dataEl) return;
  var data = {};
  try { data = JSON.parse(dataEl.textContent); } catch (e) { return; }
  var later = form.querySelector("[data-kr-later]"), rateEl = form.querySelector("[data-kr-rate]");
  var day = form.querySelector("[name=booking_day]"), slot = form.querySelector("[name=booking_slot]");
  var lng = form.querySelector("[name=lng]"), guideInput = form.querySelector("[name=price_guide]");
  var box = form.querySelector("[data-kr-estimate]"), tasks = form.querySelector("[data-kr-tasks]"), out = form.querySelector("[data-kr-estimate-out]");
  var btnNow = form.querySelector("[data-kr-submit-now]"), btnLater = form.querySelector("[data-kr-submit-later]");

  function val(name) { var c = form.querySelector("[name=" + name + "]:checked"); return c ? c.value : ""; }
  // Kenya and Nigeria are far apart: the pin's longitude tells us which price list applies (Kenya by default).
  function country() { var x = parseFloat(lng && lng.value); return (!isNaN(x) && x < 20) ? "NG" : "KE"; }

  function showRate() {
    if (!rateEl) return;
    var r = (data.rates || {})[country()] || {}, label = "";
    if (val("when") === "later") { if (day.value && slot.value !== "") label = (r.slots || {})[day.value + "|" + slot.value] || ""; }
    else label = r.now || "";
    rateEl.hidden = !label;
    rateEl.innerHTML = label ? '<i class="bi bi-moon-stars" aria-hidden="true"></i> ' + escapeHtml(label) +
      ' <span class="text-muted">' + escapeHtml(rateEl.dataset.note || "") + "</span>" : "";
  }
  function escapeHtml(s) { return String(s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }

  function showWhen() {
    var isLater = val("when") === "later";
    if (later) later.hidden = !isLater;
    if (btnNow) btnNow.hidden = isLater;
    if (btnLater) btnLater.hidden = !isLater;
    showRate();
  }

  function showTasks() {
    if (!box) return;
    var trade = val("service_type"), list = ((data.guides || {})[country()] || []).filter(function (g) { return g.service === trade; });
    tasks.innerHTML = "";
    box.hidden = !list.length;
    if (!list.length) { guideInput.value = ""; out.hidden = true; return; }
    var chosen = guideInput.value;
    list.forEach(function (g) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "kr-task"; b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(String(g.id) === chosen));
      b.innerHTML = '<span class="kr-task__name"></span><span class="kr-task__price"></span>';
      b.querySelector(".kr-task__name").textContent = g.task;
      b.querySelector(".kr-task__price").textContent = g.range;
      b.addEventListener("click", function () {
        guideInput.value = String(g.id) === guideInput.value ? "" : g.id;
        showTasks();
      });
      tasks.appendChild(b);
    });
    var pick = list.filter(function (g) { return String(g.id) === guideInput.value; })[0];
    if (!pick && guideInput.value) guideInput.value = "";
    out.hidden = !pick;
    if (pick) out.innerHTML = "<strong>" + escapeHtml(pick.range) + "</strong>" + (pick.note ? " · " + escapeHtml(pick.note) : "");
  }

  form.addEventListener("change", function (e) {
    var n = e.target.name;
    if (n === "when" || n === "booking_day" || n === "booking_slot") showWhen();
    if (n === "service_type") showTasks();
  });
  // The pin may move to Nigeria or back: refresh the price list when the hidden longitude changes.
  var lastCountry = country();
  setInterval(function () { var c = country(); if (c !== lastCountry) { lastCountry = c; showTasks(); showRate(); } }, 1000);
  showWhen(); showTasks();
})();
