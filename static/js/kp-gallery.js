/* Project photos: full-screen lightbox (tap, swipe, arrow keys, Esc) and before/after comparison slider. */
(function () {
  // ---- before / after
  document.querySelectorAll(".kp-ba").forEach(function (ba) {
    var range = ba.querySelector("input[type=range]");
    function set(v) { ba.style.setProperty("--pos", v + "%"); }
    range.addEventListener("input", function () { set(range.value); });
    set(range.value);
  });

  // ---- lightbox
  var links = Array.prototype.slice.call(document.querySelectorAll("[data-lightbox]"));
  if (!links.length) return;
  var box = document.createElement("div");
  box.className = "kp-lightbox"; box.hidden = true;
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-label", "Photo viewer");
  box.innerHTML = '<button type="button" class="kp-lightbox__close" aria-label="Close">&times;</button>' +
    '<button type="button" class="kp-lightbox__nav kp-lightbox__prev" aria-label="Previous photo">&#8249;</button>' +
    '<figure><img alt=""><figcaption></figcaption></figure>' +
    '<button type="button" class="kp-lightbox__nav kp-lightbox__next" aria-label="Next photo">&#8250;</button>' +
    '<div class="kp-lightbox__count" aria-live="polite"></div>';
  document.body.appendChild(box);
  var img = box.querySelector("img"), cap = box.querySelector("figcaption"), count = box.querySelector(".kp-lightbox__count");
  var i = 0, lastFocus = null;
  function show(n) {
    i = (n + links.length) % links.length;
    var a = links[i];
    img.src = a.getAttribute("href"); img.alt = a.dataset.caption || "";
    cap.textContent = a.dataset.caption || ""; count.textContent = (i + 1) + " / " + links.length;
  }
  function open(n) { lastFocus = document.activeElement; show(n); box.hidden = false; document.body.style.overflow = "hidden"; box.querySelector(".kp-lightbox__close").focus(); }
  function close() { box.hidden = true; document.body.style.overflow = ""; if (lastFocus) lastFocus.focus(); }
  links.forEach(function (a, n) { a.addEventListener("click", function (e) { e.preventDefault(); open(n); }); });
  box.querySelector(".kp-lightbox__close").addEventListener("click", close);
  box.querySelector(".kp-lightbox__prev").addEventListener("click", function () { show(i - 1); });
  box.querySelector(".kp-lightbox__next").addEventListener("click", function () { show(i + 1); });
  box.addEventListener("click", function (e) { if (e.target === box) close(); });
  document.addEventListener("keydown", function (e) {
    if (box.hidden) return;
    if (e.key === "Escape") close(); else if (e.key === "ArrowLeft") show(i - 1); else if (e.key === "ArrowRight") show(i + 1);
  });
  var x0 = null;
  box.addEventListener("touchstart", function (e) { x0 = e.touches[0].clientX; }, { passive: true });
  box.addEventListener("touchend", function (e) {
    if (x0 === null) return; var dx = e.changedTouches[0].clientX - x0;
    if (Math.abs(dx) > 50) show(dx < 0 ? i + 1 : i - 1); x0 = null;
  });
})();
