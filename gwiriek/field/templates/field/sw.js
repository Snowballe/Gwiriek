// Gwiriek service worker for the field pages (scope {{ scope }}).
//
// - Application shell (style, scripts, icons, offline page): cache first, one cache per
//   asset version, older versions deleted on activation. A page kept before an update
//   asks for the assets of its own version: it gets the current ones, matched by path.
// - Field pages: network first. A page marked cacheable by the server is kept, without its
//   query string; without a connection the kept copy is served, else the offline page.
// - Search without a connection: the label, serial number or QR URL is looked up in the
//   offline index kept by "Prepare offline use".
// - When the session has ended (redirect to the login page), the kept pages are deleted:
//   they hold the company's data. Inspections waiting to be sent are not stored here.
"use strict";

const VERSION = "{{ version|escapejs }}";
const SHELL_CACHE = "gwiriek-shell-" + VERSION;
const PAGES_CACHE = "gwiriek-pages";
const SCOPE = "{{ scope|escapejs }}";
const OFFLINE_URL = "{{ offline_url|escapejs }}";
const INDEX_URL = SCOPE + "offline/index.json";
const LOGIN_PATH = "{{ login_path|escapejs }}";
const CACHEABLE_HEADER = "{{ cacheable_header|escapejs }}";
const SHELL = [{% for url in shell %}"{{ url|escapejs }}", {% endfor %}OFFLINE_URL];
const SHELL_PATHS = SHELL.map((url) => new URL(url, self.location.href).pathname);
const NOT_PAGES = [SCOPE + "sw.js", SCOPE + "manifest.webmanifest", INDEX_URL];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith("gwiriek-shell-") && name !== SHELL_CACHE)
            .map((name) => caches.delete(name))
        )
      )
      .then(() => self.clients.claim())
  );
});

function pageKey(url) {
  const parsed = new URL(url);
  return parsed.origin + parsed.pathname;
}

async function fromShell(request) {
  const cached =
    (await caches.match(request, { cacheName: SHELL_CACHE })) ||
    (await caches.match(request, { cacheName: SHELL_CACHE, ignoreSearch: true }));
  return cached || fetch(request);
}

async function findOffline(url) {
  // Resolve a search (?q=) with the offline index: same rules as the server, exact match.
  const query = (url.searchParams.get("q") || "").trim();
  if (!query) return null;
  const response = await caches.match(INDEX_URL, { cacheName: PAGES_CACHE });
  if (!response) return null;
  const index = await response.json();
  let wanted = query.toLowerCase();
  try {
    const scanned = new URL(query);
    if (scanned.host === url.host) wanted = scanned.pathname;
  } catch (error) {
    // Not a URL: a label or a serial number.
  }
  const found = index.items.find(
    (item) =>
      item.url === wanted ||
      [item.label, item.serial_number].some((value) => value && value.toLowerCase() === wanted)
  );
  return found ? Response.redirect(found.url, 303) : null;
}

async function fromNetworkFirst(request) {
  const url = new URL(request.url);
  try {
    const response = await fetch(request.url, { credentials: "same-origin" });
    if (response.redirected) {
      if (new URL(response.url).pathname.startsWith(LOGIN_PATH)) {
        await caches.delete(PAGES_CACHE);
      }
      // A navigation cannot be answered with a followed redirect: send the browser there.
      return Response.redirect(response.url, 303);
    }
    if (response.ok && response.headers.get(CACHEABLE_HEADER) === "1") {
      const copy = response.clone();
      caches.open(PAGES_CACHE).then((cache) => cache.put(pageKey(request.url), copy));
    }
    return response;
  } catch (error) {
    const cached = await caches.match(pageKey(request.url), { cacheName: PAGES_CACHE });
    if (cached && !url.searchParams.has("q")) return cached;
    const found = await findOffline(url);
    if (found) return found;
    if (request.mode === "navigate") {
      const offline = await caches.match(OFFLINE_URL, { cacheName: SHELL_CACHE });
      if (offline) return offline;
    }
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (SHELL_PATHS.includes(url.pathname)) {
    event.respondWith(fromShell(request));
  } else if (url.pathname.startsWith(SCOPE) && !NOT_PAGES.includes(url.pathname)) {
    event.respondWith(fromNetworkFirst(request));
  }
});
