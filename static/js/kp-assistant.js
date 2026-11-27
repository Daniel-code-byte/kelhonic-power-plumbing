/* Kelhonic chat assistant: the chat window. Answers come from /assistant/message/.
   The conversation is kept for this browser tab (sessionStorage) so it survives moving between pages.
   On the offline preview (body[data-preview]) it answers from a static file instead. */
(function () {
  "use strict";
  var root = document.querySelector("[data-bot]");
  if (!root) return;

  var panel = root.querySelector(".kp-bot__panel"),
      toggle = root.querySelector("[data-bot-toggle]"),
      log = root.querySelector("[data-bot-log]"),
      chipsBox = root.querySelector("[data-bot-chips]"),
      form = root.querySelector("[data-bot-form]"),
      input = root.querySelector("#kp-bot-input"),
      sendBtn = root.querySelector(".kp-bot__send"),
      endpoint = root.getAttribute("data-endpoint"),
      pageLang = root.getAttribute("data-lang") || "en",
      lang = pageLang,
      demo = document.body.hasAttribute("data-preview"),
      KEY = "kp-bot-v1",
      busy = false,
      demoData = null;

  var T = {
    en: { offline: "Sorry, I can't connect right now. Please check your internet, or reach our team on WhatsApp or by phone.",
          gpsFail: "I couldn't get your location. Please type your town or area instead.",
          myLoc: "📍 My location", typing: "Assistant is typing",
          demoTask: "In this preview, tasks like quote requests, receipt checks and technician search don't run. They work on the live website.",
          whatsapp: "WhatsApp us" },
    sw: { offline: "Samahani, siwezi kuunganisha sasa. Angalia intaneti yako, au wasiliana na timu yetu kwa WhatsApp au simu.",
          gpsFail: "Sikuweza kupata mahali ulipo. Tafadhali andika mji au eneo lako.",
          myLoc: "📍 Mahali nilipo", typing: "Msaidizi anaandika",
          demoTask: "Kwenye onyesho hili, kazi kama ombi la nukuu, kuthibitisha risiti na kutafuta fundi hazifanyi kazi. Zinafanya kazi kwenye tovuti halisi.",
          whatsapp: "Tuandikie WhatsApp" }
  };
  function t(k) { return (T[lang] || T.en)[k]; }

  /* ---------- storage ---------- */
  var store = { items: [], chips: [], input: null, lang: lang };
  try { var saved = JSON.parse(sessionStorage.getItem(KEY) || "null"); if (saved && saved.items) store = saved; } catch (e) {}
  function persist() {
    store.items = store.items.slice(-60);
    try { sessionStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {}
  }

  /* ---------- rendering ---------- */
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function inline(s) { return esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"); }
  function format(text) {
    var out = [], list = null;
    String(text || "").split("\n").forEach(function (line) {
      if (/^- /.test(line)) { if (!list) { list = []; } list.push("<li>" + inline(line.slice(2)) + "</li>"); return; }
      if (list) { out.push("<ul>" + list.join("") + "</ul>"); list = null; }
      if (line.trim()) out.push("<p>" + inline(line) + "</p>");
    });
    if (list) out.push("<ul>" + list.join("") + "</ul>");
    return out.join("");
  }
  var ICON = { tel: "telephone-fill", wa: "whatsapp", mail: "envelope-fill", map: "geo-alt-fill", page: "arrow-up-right" };
  function safeUrl(u) { return /^(https?:|tel:|mailto:|\/)/i.test(u || "") ? u : "#"; }

  function addBubble(item, animate) {
    var wrap = document.createElement("div");
    wrap.className = "kp-bot__msg kp-bot__msg--" + item.who + (animate ? " is-new" : "");
    if (item.text) {
      var b = document.createElement("div");
      b.className = "kp-bot__bubble";
      if (item.who === "me") b.textContent = item.text; else b.innerHTML = format(item.text);
      wrap.appendChild(b);
    }
    if (item.links && item.links.length) {
      var l = document.createElement("div");
      l.className = "kp-bot__links";
      item.links.forEach(function (lk) {
        var a = document.createElement("a");
        a.className = "kp-bot__link kp-bot__link--" + (lk.kind || "page");
        a.href = safeUrl(lk.url);
        if (/^https?:/i.test(lk.url) && lk.url.indexOf(location.origin) !== 0) { a.target = "_blank"; a.rel = "noopener"; }
        a.innerHTML = '<i class="bi bi-' + (ICON[lk.kind] || ICON.page) + '" aria-hidden="true"></i>' + esc(lk.label);
        l.appendChild(a);
      });
      wrap.appendChild(l);
    }
    log.appendChild(wrap);
    log.scrollTop = log.scrollHeight;
  }

  function renderChips(chips) {
    chipsBox.innerHTML = "";
    (chips || []).forEach(function (c) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "kp-bot__chip" + (c.send === "/cancel" ? " kp-bot__chip--quiet" : "");
      b.textContent = c.label;
      b.addEventListener("click", function () { chipClicked(c); });
      chipsBox.appendChild(b);
    });
    chipsBox.hidden = !(chips && chips.length);
  }

  function setInput(spec) {
    var type = spec && spec.type;
    input.setAttribute("inputmode", type === "tel" ? "tel" : type === "email" ? "email" : "text");
    input.setAttribute("autocomplete", type === "tel" ? "tel" : type === "email" ? "email" : "off");
    input.placeholder = (spec && spec.placeholder) || input.getAttribute("data-default-placeholder");
    input.rows = type === "textarea" ? 3 : 1;
  }

  function showTyping(on) {
    var el = log.querySelector(".kp-bot__typing");
    if (on && !el) {
      el = document.createElement("div");
      el.className = "kp-bot__msg kp-bot__msg--bot kp-bot__typing";
      el.setAttribute("aria-label", t("typing"));
      el.innerHTML = '<div class="kp-bot__bubble"><span></span><span></span><span></span></div>';
      log.appendChild(el);
      log.scrollTop = log.scrollHeight;
    } else if (!on && el) { el.remove(); }
  }

  function receive(data) {
    if (data.lang) { lang = data.lang; store.lang = lang; }
    (data.messages || []).forEach(function (m) {
      var item = { who: "bot", text: m.text, links: m.links || [] };
      store.items.push(item);
      addBubble(item, true);
    });
    store.chips = data.chips || [];
    store.input = data.input || null;
    renderChips(store.chips);
    setInput(store.input);
    persist();
  }

  function offline() {
    var wa = document.querySelector(".kp-wa-float");
    receive({ messages: [{ text: t("offline"), links: wa ? [{ label: t("whatsapp"), url: wa.href, kind: "wa" }] : [] }],
              chips: store.chips });
  }

  /* ---------- talking to the server ---------- */
  function csrf() {
    var f = form.querySelector("input[name=csrfmiddlewaretoken]");
    if (f && f.value) return f.value;
    var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function send(text, label) {
    if (busy) return;
    if (label !== null) {
      var me = { who: "me", text: label || text };
      if (me.text) { store.items.push(me); addBubble(me, true); }
    }
    renderChips([]);
    busy = true; sendBtn.disabled = true; showTyping(true);
    var done = function (data) {
      setTimeout(function () { showTyping(false); busy = false; sendBtn.disabled = false; receive(data); }, 280);
    };
    if (demo) { demoReply(text).then(done); return; }
    fetch(endpoint, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest" },
      body: JSON.stringify({ text: text, lang: pageLang, page: location.pathname })
    }).then(function (r) {
      if (!r.ok && r.status !== 429) throw new Error(r.status);
      return r.json();
    }).then(done).catch(function () { showTyping(false); busy = false; sendBtn.disabled = false; offline(); });
  }

  function chipClicked(c) {
    if (c.send === "/gps") {
      if (!navigator.geolocation) { receive({ messages: [{ text: t("gpsFail") }], chips: store.chips }); return; }
      renderChips([]);
      navigator.geolocation.getCurrentPosition(function (p) {
        send("/gps:" + p.coords.latitude.toFixed(5) + "," + p.coords.longitude.toFixed(5), t("myLoc"));
      }, function () {
        receive({ messages: [{ text: t("gpsFail") }], chips: [{ label: lang === "sw" ? "Ghairi" : "Cancel", send: "/cancel" }] });
        input.focus();
      }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
      return;
    }
    send(c.send, c.label);
  }

  /* ---------- open / close ---------- */
  function open(on) {
    panel.hidden = !on;
    root.classList.toggle("is-open", on);
    toggle.setAttribute("aria-expanded", on ? "true" : "false");
    document.documentElement.classList.toggle("kp-bot-lock", on && window.matchMedia("(max-width: 575.98px)").matches);
    if (on) {
      var wa = document.getElementById("kp-wa-panel"), wb = document.querySelector("[data-wa-toggle]");
      if (wa && !wa.hidden) { wa.hidden = true; if (wb) wb.setAttribute("aria-expanded", "false"); }
      if (!store.items.length) send("", null);
      setTimeout(function () { input.focus({ preventScroll: true }); }, 60);
      log.scrollTop = log.scrollHeight;
    }
  }

  // restore the conversation from this tab
  store.items.forEach(function (it) { addBubble(it, false); });
  renderChips(store.chips);
  setInput(store.input);
  if (store.lang && store.pageLang === pageLang) lang = store.lang;
  store.pageLang = pageLang;

  toggle.addEventListener("click", function () { open(panel.hidden); });
  root.querySelector("[data-bot-close]").addEventListener("click", function () { open(false); toggle.focus(); });
  root.querySelector("[data-bot-restart]").addEventListener("click", function () {
    log.innerHTML = ""; store = { items: [], chips: [], input: null, lang: pageLang, pageLang: pageLang };
    lang = pageLang; persist(); send("", null);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) { open(false); toggle.focus(); } });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var v = input.value.trim();
    if (!v || busy) return;
    input.value = ""; input.style.height = "";
    send(v.charAt(0) === "/" ? v.slice(1) || "?" : v);
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event("submit", { cancelable: true })); }
  });
  input.addEventListener("input", function () { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; });
  // links inside answers that stay on this site keep the chat open on the next page
  log.addEventListener("click", function (e) { var a = e.target.closest("a"); if (a && a.target !== "_blank") persist(); });

  /* ---------- offline preview: answers from a static file ---------- */
  function demoReply(text) {
    var load = demoData ? Promise.resolve(demoData) : fetch(root.getAttribute("data-demo")).then(function (r) { return r.json(); })
      .then(function (d) { demoData = d; return d; });
    return load.then(function (d) { return demoAnswer(d, text); }).catch(function () {
      return { messages: [{ text: t("offline") }], chips: [] };
    });
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/[^a-z0-9@.\s]/g, " ").replace(/\s+/g, " ").trim(); }
  function has(n, kw) { return (" " + n + " ").indexOf(" " + kw + " ") >= 0; }
  function demoAnswer(d, text) {
    var A = function (k) { return d.answers[lang + k] || d.answers["en" + k]; };
    var menu = A("/menu").chips;
    var task = { messages: [{ text: t("demoTask") }], chips: menu };
    if (!text) return A("/start");
    if (text === "/cancel") return A("/menu");
    if (text.charAt(0) === "/") {
      var base = text.split(":")[0];
      if (A(text)) return A(text);
      if (["/find", "/quote", "/verify", "/message", "/gps", "/trade", "/country", "/type", "/yes", "/no", "/skip", "/resume"].indexOf(base) >= 0) return task;
      return A("/menu");
    }
    var n = norm(text), k;
    if (/\b(habari|jambo|nataka|tafadhali|asante|fundi|bei|wapi|umeme|bomba)\b/.test(n)) lang = "sw";
    for (k in d.safety) {
      if (d.emergency.indexOf(k) >= 0 && d.safety[k].some(function (w) { return has(n, w); })) return A("/safety:" + k);
    }
    var best = "", bestS = 0;
    for (k in d.intents) {
      var s = 0;
      d.intents[k].forEach(function (w, i) { if (has(n, w)) s += d.weights[k][i]; });
      if (s > bestS) { best = k; bestS = s; }
    }
    if (best === "quote" && /\b(price|prices|cost|how much|charge|rates|fee|bei|gharama|ngapi)\b/.test(n)) return A("#pricing");
    var map = { services: "/services", contact: "/contact", location: "/location", hours: "/hours", pay: "/pay",
                report: "/report", human: "/human", safety: "/safety" };
    if (bestS > 0) {
      if (map[best]) return A(map[best]);
      if (["find", "quote", "verify", "message"].indexOf(best) >= 0) return task;
      if (A("#" + best)) return A("#" + best);
    }
    for (k in d.safety) {
      if (d.emergency.indexOf(k) < 0 && d.safety[k].some(function (w) { return has(n, w); })) return A("/safety:" + k);
    }
    return { messages: [{ text: lang === "sw" ? "Samahani, sijaelewa vizuri. Ninaweza kusaidia na haya:" : "Sorry, I'm not sure I understood. I can help with these:" }], chips: menu };
  }
})();
