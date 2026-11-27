/* Dashboard/admin: click a map to fill latitude/longitude fields. Loads Leaflet only on pages that need it. */
(function () {
  var lat = document.querySelector('input[name="latitude"]'), lng = document.querySelector('input[name="longitude"]');
  if (!lat || !lng) return;
  // Exact Leaflet addresses come from the page (they carry a version hash on the live site).
  var me = document.querySelector('script[src*="kp-map-picker"]');
  var base = ((me && me.getAttribute("src")) || "").replace(/js\/kp-map-picker[^\/]*$/, "");
  var leafletCss = (me && me.getAttribute("data-leaflet-css")) || base + "vendor/leaflet/leaflet.css";
  var leafletJs = (me && me.getAttribute("data-leaflet-js")) || base + "vendor/leaflet/leaflet.js";
  function icons() {
    // Point Leaflet's default pin at the exact image files (its own guess fails with hashed file names).
    if (!me || !window.L || !me.getAttribute("data-leaflet-icon")) return;
    L.Icon.Default.prototype.options.imagePath = "";
    L.Icon.Default.mergeOptions({
      iconUrl: me.getAttribute("data-leaflet-icon"),
      iconRetinaUrl: me.getAttribute("data-leaflet-icon2x"),
      shadowUrl: me.getAttribute("data-leaflet-shadow")
    });
  }
  function load(cb) {
    var done = function () { icons(); cb(); };
    if (window.L) return done();
    var css = document.createElement("link"); css.rel = "stylesheet"; css.href = leafletCss; document.head.appendChild(css);
    var s = document.createElement("script"); s.src = leafletJs; s.onload = done; document.head.appendChild(s);
  }
  load(function () {
    var holder = document.createElement("div");
    holder.className = "kp-picker-map";
    var hint = document.createElement("p");
    hint.className = "small text-muted mt-2 mb-0";
    hint.textContent = "Click the map (or drag the pin) to set the position. Zoom in for accuracy.";
    var anchor = lng.closest(".col-md-6, .form-row, .row") || lng.parentNode;
    anchor.parentNode.insertBefore(holder, anchor.nextSibling);
    holder.parentNode.insertBefore(hint, holder.nextSibling);
    var start = lat.value && lng.value ? [parseFloat(lat.value), parseFloat(lng.value)] : [0.4, 37.6];
    var map = L.map(holder).setView(start, lat.value ? 14 : 6);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
    var marker = null;
    function set(ll) {
      lat.value = ll.lat.toFixed(6); lng.value = ll.lng.toFixed(6);
      if (!marker) { marker = L.marker(ll, { draggable: true }).addTo(map); marker.on("dragend", function () { set(marker.getLatLng()); }); }
      else marker.setLatLng(ll);
    }
    if (lat.value && lng.value) set(L.latLng(start[0], start[1]));
    map.on("click", function (e) { set(e.latlng); });
  });
})();
