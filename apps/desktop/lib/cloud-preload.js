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
// The doors this shell takes from the team page: 'personal' is "This computer" (lib/cloudroutes.js
// PERSONAL_PATH), 'menu' the workspace menu, which the shell draws, 'github' a Connect GitHub finished
// by the app instead of a sign-in in the browser (lib/githubfinish.js). Doors, never a list: the team page is not told this computer's workspaces.
contextBridge.exposeInMainWorld('varicCloudHandsBack', Object.freeze(['personal', 'menu', 'github']));
