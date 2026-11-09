// Static render — no backend, no network. The point is that the DOM is non-empty so the
// capture classifies as `ok`. This fixture is a §4.2 check-7 EROFS canary: Vite writes its
// dep cache (node_modules/.vite) at boot, which needs the phase-2 :O overlay. If a future
// change regresses phase-2 to a :ro work volume, this fixture flips to boot_timeout — alert.
document.querySelector('#app').innerHTML =
  '<main><h1>Vite canary booted</h1>' +
  '<p>If you can read this in the capture, the phase-2 overlay is intact.</p></main>';
