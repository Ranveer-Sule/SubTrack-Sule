// Change the version to make browsers throw away the old cache and take the new files.
const CACHE_NAME = "subtrack-v1";

// Only SubTrack's own appearance is stored. No page containing subscriptions or costs is ever cached.
const PRECACHE = [
    "/static/css/style.css",
    "/static/offline.html",
    "/static/icons/icon-192.png",
    "/static/icons/icon-512.png"
];

self.addEventListener("install", function (event) {
    event.waitUntil(
        caches.open(CACHE_NAME).then(function (cache) {
            return cache.addAll(PRECACHE);
        })
    );
    self.skipWaiting();
});

// Remove caches left behind by an older version.
self.addEventListener("activate", function (event) {
    event.waitUntil(
        caches.keys().then(function (names) {
            const old = [];
            for (const name of names) {
                if (name !== CACHE_NAME) {
                    old.push(caches.delete(name));
                }
            }
            return Promise.all(old);
        })
    );
    self.clients.claim();
});

self.addEventListener("fetch", function (event) {
    // Never touch form submissions, so logging in, saving and deleting always reach the server.
    if (event.request.method !== "GET") {
        return;
    }

    // A page request goes to the server first. The reply is not cached because it holds the user's subscriptions.
    if (event.request.mode === "navigate") {
        event.respondWith(
            fetch(event.request).catch(function () {
                return caches.match("/static/offline.html");
            })
        );
        return;
    }

    // Stylesheet and icons come from the cache first so the app still looks right.
    event.respondWith(
        caches.match(event.request).then(function (cached) {
            if (cached) {
                return cached;
            }
            return fetch(event.request);
        })
    );
});
