// The cloud view's preload (lib/cloudview.js). That view shows the HOSTED server's web
// UI — a remote site — so this is deliberately not preload.js: no `window.varic`, no method,
// no ipcRenderer. It sets ONE inert boolean, which the hosted page reads to treat the browser
// as the operator instead of sending it to the "get the app" page
// (apps/frontend/src/utils/runnerStatus.ts, isCloudWindowHost).
//
// A product gate, not a security boundary: the page could set the same global itself, and it
// unlocks nothing the signed-in session does not already answer for.
// test/cloud_preload.test.js pins the surface at exactly this one key.
const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('varicCloudWindow', true);
