/* Overview charts. Data comes from the server via json_script — no figures live here. */
(function () {
  "use strict";
  var el = document.getElementById("chart-data");
  if (!el || !window.Chart) return;
  var data = JSON.parse(el.textContent);

  var NAVY = "#102B50", BLUE = "#164B79", COPPER = "#E7A94B", SKY = "#5F9AD0", SILVER = "#929CA8", GRID = "#E9EDF2";
  var SERIES = [NAVY, COPPER, SKY, SILVER];
  var STATUS = ["#929CA8", "#C9A15B", "#E7A94B", "#164B79", "#B9C2CD", "#5F9AD0", "#1E6B42", "#A2271B"];

  Chart.defaults.font.family = '"Barlow", system-ui, sans-serif';
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#5E6B7C";
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.plugins.legend.labels.boxHeight = 10;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 400 };

  var axes = {
    x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 12 } },
    y: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, ticks: { precision: 0 } }
  };

  function make(id, cfg) {
    var canvas = document.getElementById(id);
    if (canvas) new Chart(canvas, cfg);
  }

  if (data.enquiries) make("c-enquiries", {
    type: "bar",
    data: { labels: data.enquiries.labels, datasets: [{ label: "Enquiries", data: data.enquiries.data, backgroundColor: NAVY, borderRadius: 2, maxBarThickness: 28 }] },
    options: { plugins: { legend: { display: false } }, scales: axes }
  });

  if (data.quotations) make("c-quotations", {
    type: "line",
    data: { labels: data.quotations.labels, datasets: [{ label: "Quotations issued", data: data.quotations.data, borderColor: COPPER, backgroundColor: COPPER, pointRadius: 3, cubicInterpolationMode: "monotone" }] },
    options: { plugins: { legend: { display: false } }, scales: axes }
  });

  if (data.revenue) make("c-revenue", {
    type: "line",
    data: { labels: data.revenue.labels, datasets: data.revenue.datasets.map(function (d, i) {
      return { label: d.label, data: d.data, borderColor: SERIES[i % 4], backgroundColor: SERIES[i % 4], pointRadius: 2, cubicInterpolationMode: "monotone", yAxisID: i === 0 ? "y" : "y1" };
    }) },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        x: axes.x,
        y: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, title: { display: true, text: data.revenue.datasets[0] ? data.revenue.datasets[0].label.split(" ")[0] : "" } },
        y1: { beginAtZero: true, position: "right", grid: { display: false }, border: { display: false }, display: data.revenue.datasets.length > 1,
              title: { display: true, text: data.revenue.datasets[1] ? data.revenue.datasets[1].label.split(" ")[0] : "" } }
      }
    }
  });

  if (data.project_status) make("c-status", {
    type: "doughnut",
    data: { labels: data.project_status.labels, datasets: [{ data: data.project_status.data, backgroundColor: STATUS, borderWidth: 2, borderColor: "#fff" }] },
    options: { cutout: "62%", plugins: { legend: { position: "right" } } }
  });

  if (data.services) make("c-services", {
    type: "bar",
    data: { labels: data.services.labels, datasets: data.services.datasets.map(function (d, i) {
      return { label: d.label, data: d.data, backgroundColor: [NAVY, COPPER][i % 2], borderRadius: 2, maxBarThickness: 18 };
    }) },
    options: { indexAxis: "y", scales: { x: { beginAtZero: true, grid: { color: GRID }, ticks: { precision: 0 } }, y: { grid: { display: false } } } }
  });

  if (data.countries) make("c-countries", {
    type: "bar",
    data: { labels: data.countries.labels, datasets: data.countries.datasets.map(function (d, i) {
      return { label: d.label, data: d.data, backgroundColor: SERIES[i % 4], borderRadius: 2, maxBarThickness: 26 };
    }) },
    options: { scales: axes }
  });
})();
