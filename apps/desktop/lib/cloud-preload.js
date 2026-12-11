// The cloud view's preload (lib/cloudview.js). That view shows the HOSTED server's web
// UI — a remote site — so this is deliberately not preload.js: no `window.varic`, no method,
// no ipcRenderer. It sets two inert values; the first is a boolean which the hosted page reads to treat the browser
// as the operator instead of sending it to the "get the app" page
// (apps/frontend/src/utils/runnerStatus.ts, isCloudWindowHost).
//
// A product gate, not a security boundary: the page could set the same global itself, and it
// unlocks nothing the signed-in session does not already answer for.
// test/cloud_preload.test.js pins the surface at exactly these two keys.
const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('varicCloudWindow', true);
// The local pages this shell hands back from the hosted view (lib/cloudroutes.js `mixedList`):
// an older shell has none, so the hosted page never offers a door it would not open.
contextBridge.exposeInMainWorld('varicCloudHandsBack', Object.freeze(['slack-computer']));
