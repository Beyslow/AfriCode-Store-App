// app/static/js/sw.js
//
//  - Saves the stylesheet when it installs, so the app can open with no internet.
//  - For every page: ask the server first (fresh numbers); if the server can't be reached,
//    show the last saved copy instead.
//  - Never touches anything that changes data (POST): sales, restocks and logins always go to the server.

const VERSION = "v6";                                  // change this to throw away every saved copy
const STATIC_CACHE = `africode-static-${VERSION}`;     // stylesheet and images: not private
const PAGE_CACHE = `africode-pages-${VERSION}`;        // pages hold a shop's numbers, so they're wiped on logout

const STATIC_FILES = ["/static/css/style.css", "/static/js/outbox.js", "/static/js/sync-status.js"];

// Never saved: these change depending on who is using the phone
const NEVER_SAVE = ["/login", "/link-device", "/signup"];

const WAIT_FOR_SERVER_MS = 5000;                       // on a weak connection, give up after 5 seconds and use the saved copy

// The one-time messages ("Sale recorded", "Welcome back") are cut out of every saved copy
const FLASH_MESSAGE = /<p class="flash-msg[^"]*">[\s\S]*?<\/p>/g;

const OFFLINE_PAGE = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Offline</title>
  <link rel="stylesheet" href="/static/css/style.css">
</head>
<body class="plain-page">
  <h1 class="page-title">You're offline</h1>
  <p class="empty">This page hasn't been saved on this phone yet. Reconnect and try again.</p>
  <button class="btn btn-blue" onclick="location.reload()">Try again</button>
</body>
</html>`;

// ---------- Install: save the files every page needs ----------
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) =>
      // cache: "reload" skips the browser's own cache, so we save the real current file
      cache.addAll(STATIC_FILES.map((url) => new Request(url, { cache: "reload" })))
    )
  );
  self.skipWaiting();                                  // start working right away instead of waiting for tabs to close
});

// ---------- Activate: delete saved copies from older versions ----------
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name !== STATIC_CACHE && name !== PAGE_CACHE)
            .map((name) => caches.delete(name))
        )
      )
      .then(() => self.clients.claim())                // take control of pages that are already open
  );
});

// ---------- Every request the app makes passes through here ----------
self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  if (request.method !== "GET") return;                // POST etc.: the browser talks to the server directly
  if (url.origin !== self.location.origin) return;     // only handle our own site
  if (url.pathname.endsWith("/photo/search")) return;

  // Someone is signing in or out: forget every saved page, so the next person never sees them
  const changingPerson = url.pathname === "/logout" || NEVER_SAVE.some((path) => url.pathname.startsWith(path));
  if (changingPerson) event.waitUntil(caches.delete(PAGE_CACHE));

  if (url.pathname === "/logout") return;              // the logout itself goes to the server as normal

  event.respondWith(networkFirst(event, url));
});

// Server first, saved copy second
async function networkFirst(event, url) {
  const request = event.request;
  const isStatic = url.pathname.startsWith("/static/");
  const canSave = isStatic || !NEVER_SAVE.some((path) => url.pathname.startsWith(path));

  const network = fetch(request);                      // start asking the server
  network.catch(() => {});                             // if we stop waiting, a late failure shouldn't print a red error

  try {
    const response = await withTimeout(network, WAIT_FOR_SERVER_MS);
    if (canSave) event.waitUntil(remember(request, response.clone(), isStatic));
    return response;
  } catch (error) {
    // The server didn't answer in time, or there is no connection at all
    const saved = await caches.match(request, { ignoreVary: true });
    if (saved) return saved;

    try {
      return await network;                            // nothing saved: keep waiting for the server
    } catch (error2) {
      if (request.mode === "navigate") {               // a whole page was requested: show the friendly page
        return new Response(OFFLINE_PAGE, {
          status: 503,
          headers: { "Content-Type": "text/html; charset=utf-8" },
        });
      }
      return Response.error();                         // a missing image or file: just fail quietly
    }
  }
}

// Reject if the promise takes longer than `ms`
function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (value) => { clearTimeout(timer); resolve(value); },
      (error) => { clearTimeout(timer); reject(error); }
    );
  });
}

// Save a copy, but only when it's worth keeping
async function remember(request, response, isStatic) {
  // Only real, successful answers from our own site. Redirects (like "please log in") are never saved.
  if (!response.ok || response.type !== "basic" || response.redirected) return;

  const cache = await caches.open(isStatic ? STATIC_CACHE : PAGE_CACHE);

  if (isStatic) {
    await cache.put(request, response);
    return;
  }

  // Keep the page, but cut out its one-time messages so they can't be replayed later
  const html = (await response.text()).replace(FLASH_MESSAGE, "");
  await cache.put(request, new Response(html, {
    status: 200,
    headers: { "Content-Type": "text/html; charset=utf-8" },   // fresh headers: the old Content-Length wouldn't match any more
  }));
}