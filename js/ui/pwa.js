/* Installable app: service worker (hosted https only — never on the localhost dev server, so local edits
   always show), the "Install app" prompt, and applying updates when nothing is in progress. */
const IS_HOSTED = location.protocol === "https:" && !/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
let installPrompt = null, waitingWorker = null;

window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installPrompt = e; });
window.addEventListener("appinstalled", () => { installPrompt = null; toast("Installed — find it on your home screen."); });
const isInstalled = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

async function promptInstall() {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
}

function startUpdates() {
  if (!IS_HOSTED || !("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("sw.js").then(reg => {
    const watch = w => w && w.addEventListener("statechange", () => {
      if (w.state === "installed" && navigator.serviceWorker.controller) { waitingWorker = w; applyUpdate(); }
    });
    if (reg.waiting && navigator.serviceWorker.controller) { waitingWorker = reg.waiting; applyUpdate(); }
    reg.addEventListener("updatefound", () => watch(reg.installing));
    // Check for a new version whenever the app comes back to the foreground.
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") reg.update().catch(() => {}); });
  }).catch(() => {});
  // Reload when a NEW version takes over. On the very first visit the page is already the newest: nothing to reload.
  let replacing = !!navigator.serviceWorker.controller, reloading = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!replacing) { replacing = true; return; }
    if (!reloading) { reloading = true; location.reload(); }
  });
}

/* Swap to the new version (reloads the page) — once nothing is in progress: no workout, and nothing open over the
   screens (stretch, survey, finish screen, a sheet, a video…). Until then it keeps looking. */
const UPDATE_RETRY_MS = 2000;
let updateRetry = null;
function applyUpdate() {
  clearTimeout(updateRetry);
  if (!waitingWorker) return;
  if (session || LAYERS.some(isOpen)) { updateRetry = setTimeout(applyUpdate, UPDATE_RETRY_MS); return; }
  waitingWorker.postMessage("skipWaiting");
  waitingWorker = null;
}
