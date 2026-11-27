(function () {
  "use strict";
  var el = document.getElementById("visitors-data"), c = document.getElementById("v-daily");
  if (!el || !c || !window.Chart) return;
  var d = JSON.parse(el.textContent);
  Chart.defaults.font.family = '"Barlow", system-ui, sans-serif';
  Chart.defaults.color = "#5E6B7C";
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 400 };
  new Chart(c, {
    data: { labels: d.labels, datasets: [
      { type: "bar", label: "Visits", data: d.visits, backgroundColor: "#C9D3DF", borderRadius: 2, maxBarThickness: 18, yAxisID: "y" },
      { type: "line", label: "Enquiries", data: d.conversions, borderColor: "#E7A94B", backgroundColor: "#E7A94B", pointRadius: 2, tension: 0.3, yAxisID: "y1" }] },
    options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { labels: { boxWidth: 10 } } },
      scales: { x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 14 } },
        y: { beginAtZero: true, grid: { color: "#E9EDF2" }, border: { display: false }, ticks: { precision: 0 }, title: { display: true, text: "Visits" } },
        y1: { beginAtZero: true, position: "right", grid: { display: false }, border: { display: false }, ticks: { precision: 0 }, title: { display: true, text: "Enquiries" } } } }
  });
})();
