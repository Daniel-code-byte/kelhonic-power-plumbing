/* Business analytics charts. All figures come from the server via json_script. */
(function () {
  "use strict";
  var el = document.getElementById("analytics-data");
  if (!el || !window.Chart) return;
  var d = JSON.parse(el.textContent);
  var NAVY = "#102B50", COPPER = "#E7A94B", SKY = "#5F9AD0", SILVER = "#929CA8", GRID = "#E9EDF2";
  var SERIES = [NAVY, COPPER, SKY, SILVER];
  Chart.defaults.font.family = '"Barlow", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#5E6B7C";
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.animation = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 400 };
  var x = { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 12 } };

  var rev = document.getElementById("a-revenue");
  if (rev && d.revenue && d.revenue.length) new Chart(rev, {
    type: "line",
    data: { labels: d.labels, datasets: d.revenue.map(function (s, i) {
      return { label: s.label, data: s.data, borderColor: SERIES[i % 4], backgroundColor: SERIES[i % 4], pointRadius: 2,
               cubicInterpolationMode: "monotone", yAxisID: i === 0 ? "y" : "y1" };
    }) },
    options: { interaction: { mode: "index", intersect: false }, scales: {
      x: x,
      y: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, title: { display: true, text: d.revenue[0].label.split(" ")[0] } },
      y1: { beginAtZero: true, position: "right", grid: { display: false }, border: { display: false }, display: d.revenue.length > 1,
            title: { display: d.revenue.length > 1, text: d.revenue[1] ? d.revenue[1].label.split(" ")[0] : "" } } } }
  });

  var jobs = document.getElementById("a-jobs");
  if (jobs && d.jobs) new Chart(jobs, {
    type: "bar",
    data: { labels: d.labels, datasets: [
      { label: "Logged", data: d.jobs.logged, backgroundColor: SILVER, borderRadius: 2, maxBarThickness: 22 },
      { label: "Completed", data: d.jobs.done, backgroundColor: NAVY, borderRadius: 2, maxBarThickness: 22 }] },
    options: { scales: { x: x, y: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, ticks: { precision: 0 } } } }
  });
})();
