// Registered from /sw.js rather than /static/js/sw.js, because a service worker can only control pages at or below its own address.
if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
        navigator.serviceWorker.register("/sw.js");
    });
}
