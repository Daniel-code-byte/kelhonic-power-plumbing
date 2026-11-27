/* Public map of offices and completed projects (Leaflet + OpenStreetMap). Data comes from a json_script tag. */
(function () {
  var el = document.getElementById("kp-map");
  var dataEl = document.getElementById("kp-map-data");
  if (!el || !dataEl || !window.L) return;
  var points = JSON.parse(dataEl.textContent || "[]");
  if (!points.length) return;
  var map = L.map(el, { scrollWheelZoom: false, attributionControl: true });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  var bounds = [];
  points.forEach(function (p) {
    var icon = L.divIcon({ className: "kp-pin kp-pin--" + p.type, html: "<span></span>", iconSize: [26, 26], iconAnchor: [13, 26], popupAnchor: [0, -24] });
    var m = L.marker([p.lat, p.lng], { icon: icon, title: p.title, alt: p.title }).addTo(map);
    var box = document.createElement("div");
    var t = document.createElement("strong"); t.textContent = p.title; box.appendChild(t);
    if (p.subtitle) { var s = document.createElement("div"); s.className = "small"; s.textContent = p.subtitle; box.appendChild(s); }
    if (p.url) { var a = document.createElement("a"); a.href = p.url; a.textContent = p.type === "office" ? (el.dataset.labelDirections || "Directions") : (el.dataset.labelProject || "View project"); a.className = "small fw-semibold"; if (p.type === "office") { a.target = "_blank"; a.rel = "noopener"; } box.appendChild(a); }
    m.bindPopup(box);
    bounds.push([p.lat, p.lng]);
  });
  if (bounds.length === 1) map.setView(bounds[0], 12); else map.fitBounds(bounds, { padding: [40, 40], maxZoom: 12 });
})();
