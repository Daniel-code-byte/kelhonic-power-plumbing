{% load static %}/* Kelhonic service worker — offline shell + web push. Version {{ version }} */
const CACHE = "kelhonic-{{ version }}";
const OFFLINE_URL = "/offline/";
const PRECACHE = [
  OFFLINE_URL,
  "{% static 'css/site.css' %}", "{% static 'css/find.css' %}", "{% static 'js/kp-find.js' %}", "{% static 'css/dashboard.css' %}",
  "{% static 'css/portal.css' %}", "{% static 'css/fonts.css' %}",
  "{% static 'vendor/bootstrap/bootstrap.min.css' %}", "{% static 'vendor/bootstrap/bootstrap.bundle.min.js' %}",
  "{% static 'vendor/bootstrap-icons/bootstrap-icons.min.css' %}", "{% static 'js/site.js' %}", "{% static 'js/pwa.js' %}",
  "{% static 'images/mark.svg' %}", "{% static 'images/logo-light.svg' %}", "{% static 'images/icons/icon-192.png' %}",
  "{% static 'js/dashboard.js' %}", "{% static 'js/kp-offline.js' %}", "{% static 'js/kp-fieldgps.js' %}",
  "{% static 'vendor/motion/motion.min.js' %}", "{% static 'js/kp-motion.js' %}"
];
// Technician pages kept on the phone for use without signal (only pages the server marks with X-KP-Offline-Cache).
const FIELD_CACHE = "kp-field-v1";
const FIELD_PREFIX = "/dashboard/field/";
const PAGE_TIMEOUT_MS = 10000;   // show the saved copy if a page takes longer than this
const POST_TIMEOUT_MS = 25000;   // save the action on the phone if sending takes longer than this
// Shown only if the offline page itself could not be cached.
const FALLBACK_HTML = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
  '<title>Offline</title><body style="font-family:system-ui,sans-serif;padding:2rem;max-width:32rem;margin:auto">' +
  '<h1>You are offline</h1><p>Check your connection and try again.</p><p><a href="">Try again</a></p></body>';

self.addEventListener("install", (event) => {
  // Cache each file on its own so one missing file never stops the worker from installing.
  event.waitUntil(caches.open(CACHE)
    .then((c) => Promise.all(PRECACHE.map((u) => c.add(new Request(u, { cache: "reload" })).catch(() => null))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== FIELD_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function offlinePage() {
  return caches.match(OFFLINE_URL).then((hit) => hit || new Response(FALLBACK_HTML, {
    status: 503, headers: { "Content-Type": "text/html; charset=utf-8" }
  }));
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  // Technician actions: send now, or keep on the phone and send when there is signal again.
  if (req.method === "POST" && url.pathname.startsWith(FIELD_PREFIX + "jobs/") && !url.pathname.endsWith("/location/")) {
    event.respondWith(sendOrQueue(req));
    return;
  }
  if (req.method !== "GET") return;                 // never cache other form posts / payments
  // Technician pages: fresh from the network, the saved copy when there's no signal.
  if (req.mode === "navigate" && url.pathname.startsWith(FIELD_PREFIX)) {
    event.respondWith(fieldPage(req));
    return;
  }

  // Static assets: cache-first; only successful responses are stored.
  if (url.pathname.startsWith("{% get_static_prefix %}")) {
    event.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok && res.type === "basic") {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => null);
      }
      return res;
    })));
    return;
  }
  // Pages: always go to the network (dashboard/portal data must be fresh and private);
  // fall back to the offline page only when the network is unreachable.
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => offlinePage()));
  }
});

/* ---------------------------------------------------------------------------------------------
 * Technician offline mode
 * ------------------------------------------------------------------------------------------- */
function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then((v) => { clearTimeout(t); resolve(v); }, (e) => { clearTimeout(t); reject(e); });
  });
}

function fieldPage(req) {
  return withTimeout(fetch(req), PAGE_TIMEOUT_MS).then((res) => {
    if (res.ok && res.headers.get("X-KP-Offline-Cache") === "1") {
      const copy = res.clone();
      caches.open(FIELD_CACHE).then((c) => c.put(stripQuery(req.url), copy)).catch(() => null);
    }
    return res;
  }).catch(() => caches.open(FIELD_CACHE)
    .then((c) => c.match(stripQuery(req.url)))
    .then((hit) => hit || offlinePage()));
}

function stripQuery(u) { const x = new URL(u); return x.origin + x.pathname; }

// ---- IndexedDB queue ----------------------------------------------------------------------
function db() {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("kp-offline", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("queue", { keyPath: "id" });
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}
function store(mode, fn) {
  return db().then((d) => new Promise((resolve, reject) => {
    const tx = d.transaction("queue", mode), st = tx.objectStore("queue");
    let out;
    Promise.resolve(fn(st)).then((v) => { out = v; });
    tx.oncomplete = () => resolve(out);
    tx.onerror = () => reject(tx.error);
  }));
}
function allItems() {
  return store("readonly", (st) => new Promise((resolve) => { const r = st.getAll(); r.onsuccess = () => resolve(r.result || []); }));
}
function putItem(item) { return store("readwrite", (st) => { st.put(item); }); }
function deleteItem(id) { return store("readwrite", (st) => { st.delete(id); }); }

const LABELS = { arrive: "Check-in (I've arrived)", start: "Start work", update: "Progress update", complete: "Mark completed",
                 onmyway: "On my way", assess: "Price for approval" };

async function sendOrQueue(req) {
  const copy = req.clone();
  try {
    return await withTimeout(fetch(req), POST_TIMEOUT_MS);
  } catch (err) {
    const form = await copy.formData();
    const id = form.get("offline_id");
    const action = form.get("action") || "complete";
    if (!id || action === "onmyway" || action === "assess") {
      // Live-only actions: sharing your route or pricing needs signal now.
      return offlinePage();
    }
    const fields = [];
    for (const [name, value] of form.entries()) {
      if (value instanceof File) { if (value.size) fields.push([name, value, value.name]); }
      else fields.push([name, value]);
    }
    const job = new URL(req.url).pathname;
    await putItem({ id, url: req.url, job, action, label: LABELS[action] || "Saved action", fields,
                    user: currentUser || "", created: form.get("client_time") || new Date().toISOString(),
                    status: "pending", error: "" });
    if (self.registration.sync) { try { await self.registration.sync.register("kp-replay"); } catch (e) { /* not supported */ } }
    broadcast();
    return savedPage(job);
  }
}

function savedPage(jobPath) {
  const html = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<meta http-equiv="refresh" content="3;url=' + jobPath + '"><title>Saved on this phone</title>' +
    '<body style="font-family:system-ui,sans-serif;padding:2rem;max-width:32rem;margin:auto;color:#102B50">' +
    '<h1 style="font-size:1.4rem">Saved on this phone</h1><p>There is no signal right now. Your action is saved and will be ' +
    'sent automatically, with the time you did it, as soon as your phone is back online.</p>' +
    '<p><a href="' + jobPath + '">Back to the job</a></p></body>';
  return new Response(html, { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } });
}

let currentUser = null;
let replaying = null;

function replay(csrf) {
  if (replaying) return replaying;
  replaying = (async () => {
    const items = (await allItems()).filter((i) => i.status === "pending" && (!currentUser || i.user === currentUser || !i.user))
      .sort((a, b) => (a.created < b.created ? -1 : 1));
    for (const item of items) {
      const body = new FormData();
      for (const f of item.fields) { if (f.length === 3) body.append(f[0], f[1], f[2]); else body.append(f[0], f[1]); }
      const headers = { "X-KP-Replay": "1" };
      if (csrf) headers["X-CSRFToken"] = csrf;
      let res;
      try {
        res = await withTimeout(fetch(item.url, { method: "POST", body, headers, credentials: "same-origin", redirect: "manual" }), POST_TIMEOUT_MS);
      } catch (e) { break; }                        // still no signal: try again later
      if (res.type === "opaqueredirect" || res.status === 403) {
        item.status = "login"; item.error = "Sign in again to send this.";
        await putItem(item);
        break;
      }
      let data = {};
      try { data = await res.json(); } catch (e) { data = {}; }
      if (res.ok && data.ok) { await deleteItem(item.id); continue; }
      if (res.status === 409) { item.status = "failed"; item.error = data.error || "The office couldn't accept this."; await putItem(item); continue; }
      break;                                        // server trouble: keep it and retry later
    }
    broadcast();
  })().finally(() => { replaying = null; });
  return replaying;
}

async function broadcast() {
  const items = (await allItems()).filter((i) => !currentUser || i.user === currentUser || !i.user)
    .map((i) => ({ id: i.id, job: i.job, action: i.action, label: i.label, created: i.created, status: i.status, error: i.error }));
  const list = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  list.forEach((c) => c.postMessage({ type: "kp-queue", items }));
}

self.addEventListener("sync", (event) => {
  if (event.tag === "kp-replay") event.waitUntil(replay(null));
});

self.addEventListener("message", (event) => {
  const msg = event.data || {};
  if (msg.type === "kp-hello") {
    const user = String(msg.user || "");
    const changed = currentUser !== null && currentUser !== user;
    currentUser = user;
    event.waitUntil((async () => {
      // A different person signed in on this phone: drop the saved copies of the previous person's pages.
      if (changed || msg.reset) await caches.delete(FIELD_CACHE);
      if (navigator.onLine !== false) await replay(msg.csrf || null);
      await broadcast();
    })());
  } else if (msg.type === "kp-replay") {
    event.waitUntil(replay(msg.csrf || null));
  } else if (msg.type === "kp-dismiss") {
    event.waitUntil(deleteItem(String(msg.id)).then(broadcast));
  } else if (msg.type === "kp-logout") {
    event.waitUntil(caches.delete(FIELD_CACHE));
  } else if (msg.type === "kp-retry-login") {
    event.waitUntil(allItems().then((items) => Promise.all(items.filter((i) => i.status === "login")
      .map((i) => { i.status = "pending"; i.error = ""; return putItem(i); }))).then(() => replay(msg.csrf || null)));
  }
});

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: "Kelhonic", body: event.data && event.data.text() }; }
  const options = {
    body: data.body || "",
    icon: "/static/images/icons/icon-192.png",
    badge: "/static/images/icons/icon-192.png",
    data: { url: data.url || "/" },
  };
  if (data.tag) { options.tag = data.tag; options.renotify = true; }   // a newer alert replaces the older one
  if (data.urgent) { options.requireInteraction = true; options.vibrate = [300, 120, 300, 120, 600]; }
  event.waitUntil(self.registration.showNotification(data.title || "Kelhonic Power & Plumbing", options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) { if (c.url.endsWith(target) && "focus" in c) return c.focus(); }
    return self.clients.openWindow(target);
  }));
});
