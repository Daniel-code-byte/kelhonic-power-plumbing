/* Job chat: polls every 5 s while the page is visible, shows new messages, sends with Enter or the button. */
(function () {
  "use strict";
  document.querySelectorAll("[data-chat]").forEach(function (box) {
    var url = box.dataset.chat, list = box.querySelector("[data-chat-list]"), form = box.querySelector("[data-chat-form]");
    var err = box.querySelector("[data-chat-error]"), last = 0, timer = null, busy = false;
    var csrf = form ? (form.querySelector("[name=csrfmiddlewaretoken]") || {}).value : "";

    function empty() {
      if (!list.children.length) { var li = document.createElement("li"); li.className = "kc__empty"; li.textContent = box.dataset.msgEmpty; list.appendChild(li); }
    }
    function add(msgs) {
      if (!msgs.length) return;
      var e = list.querySelector(".kc__empty"); if (e) e.remove();
      var atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
      msgs.forEach(function (m) {
        if (m.id <= last) return;
        last = m.id;
        var li = document.createElement("li");
        li.className = "kc__msg kc__msg--" + m.sender + (m.mine ? " is-mine" : "");
        var who = document.createElement("span"); who.className = "kc__who"; who.textContent = m.mine ? "" : m.who;
        var body = document.createElement("p"); body.className = "kc__body"; body.textContent = m.body;
        var at = document.createElement("time"); at.className = "kc__at"; at.textContent = m.at;
        if (!m.mine) li.appendChild(who);
        li.appendChild(body); li.appendChild(at);
        list.appendChild(li);
      });
      if (atBottom || msgs.some(function (m) { return m.mine; })) list.scrollTop = list.scrollHeight;
    }
    function show(d) {
      add(d.messages || []);
      empty();
      if (!d.open && form) { form.hidden = true; if (err) { err.hidden = false; err.textContent = box.dataset.msgClosed; } }
    }
    function poll() {
      if (document.hidden || busy) return;
      fetch(url + "?since=" + last, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.json(); }).then(show)
        .catch(function () { if (err) { err.hidden = false; err.textContent = box.dataset.msgOffline; } });
    }
    if (form) {
      var ta = form.querySelector("textarea");
      ta.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var text = ta.value.trim();
        if (!text || busy) return;
        busy = true;
        var fd = new FormData(); fd.append("body", text);
        fetch(url + "?since=" + last, { method: "POST", credentials: "same-origin", body: fd, headers: { "X-CSRFToken": csrf, Accept: "application/json" } })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
          .then(function (res) {
            busy = false;
            if (!res.ok) { err.hidden = false; err.textContent = res.d.error || ""; return; }
            err.hidden = true; ta.value = ""; show(res.d);
          })
          .catch(function () { busy = false; err.hidden = false; err.textContent = box.dataset.msgOffline; });
      });
    }
    poll();
    timer = setInterval(poll, 5000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
  });
})();
