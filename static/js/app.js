// Registered from /sw.js rather than /static/js/sw.js, because a service worker can only control pages at or below its own address.
if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
        navigator.serviceWorker.register("/sw.js");
    });
}

// The trial end date only makes sense for a trial, so it is only shown when the status dropdown says trial. Pages without that dropdown are skipped.
const statusBox = document.getElementById("status");
const trialField = document.getElementById("trial-field");

if (statusBox && trialField) {
    function showTrialField() {
        if (statusBox.value === "trial") {
            trialField.classList.remove("hidden");
        } else {
            trialField.classList.add("hidden");
        }
    }

    statusBox.addEventListener("change", showTrialField);
    showTrialField();
}
