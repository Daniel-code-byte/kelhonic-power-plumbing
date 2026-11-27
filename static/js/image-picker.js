/* Photo fields: a clear "Choose photo" button (opens the phone gallery/camera) and an instant preview. */
(function () {
  function enhance(input) {
    if (input.dataset.kpPicker) return;
    input.dataset.kpPicker = "1";
    var wrap = document.createElement("div");
    wrap.className = "kp-picker";
    var btn = document.createElement("label");
    btn.className = "kp-picker__btn";
    btn.setAttribute("for", input.id || "");
    btn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M9 3 7.2 5H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3.2L15 3H9Zm3 5a5 5 0 1 1 0 10 5 5 0 0 1 0-10Zm0 2a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"/></svg><span>Choose photo</span>';
    var name = document.createElement("span");
    name.className = "kp-picker__name";
    name.textContent = "No photo chosen";
    var img = document.createElement("img");
    img.className = "kp-picker__preview";
    img.alt = "Selected photo preview";
    img.hidden = true;
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(btn);
    wrap.appendChild(name);
    wrap.appendChild(img);
    if (!input.id) { input.id = "kp-file-" + Math.random().toString(36).slice(2); btn.setAttribute("for", input.id); }
    input.addEventListener("change", function () {
      var f = input.files && input.files[0];
      if (!f) { name.textContent = "No photo chosen"; img.hidden = true; return; }
      name.textContent = f.name + " (" + Math.round(f.size / 1024) + " KB)";
      if (f.type.indexOf("image/") === 0 && window.URL) { img.src = URL.createObjectURL(f); img.hidden = false; }
    });
  }
  function run() { document.querySelectorAll('input[type=file][accept^="image"]').forEach(enhance); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
})();
