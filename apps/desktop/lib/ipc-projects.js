// Bodies of the folder IPC handlers: the native folder picker and the `git init` escape
// hatch. (Creating the project is lib/backend/django.js `addProject`.) The registrations
// stay in main.js (docs/CONTRIBUTING.md §3b).
//
// Electron's `dialog` arrives through ctx rather than a `require('electron')`, keeping this
// module requirable under a plain `node --test` like the rest of lib/.
const fs = require('fs');
const gitcheck = require('./gitcheck');

// Folders the USER picked in the native dialog this session. initGitRepo WRITES,
// so it accepts nothing that isn't in here (see below).
const _pickedFolders = new Set();

async function pickFolder(ctx) {
  const res = await ctx.dialog.showOpenDialog(ctx.win, { properties: ['openDirectory'] });
  if (res.canceled || !res.filePaths.length) return null;
  const dir = res.filePaths[0];
  if (!gitcheck.isGitRepo(dir)) {
    return { dir, ok: false, error: 'Not a git repository.' };
  }
  // FAIL LOUD: never silently assume 'main'. A null here means we genuinely
  // couldn't determine the default branch (no origin/HEAD, no remote, no
  // master/main, detached) — surface it so onboarding can prompt instead of
  // basing every stream off a non-existent 'main' (DOGFOOD F1).
  const default_branch = gitcheck.defaultBranch(dir);
  if (!default_branch) {
    return {
      dir,
      ok: false,
      error:
        "Couldn't detect this repo's default branch. Check out the default branch (e.g. `git checkout master`) or run `git remote set-head origin -a`, then try again.",
    };
  }
  return { dir, ok: true, default_branch };
}

// 5e: open the native folder picker and VALIDATE on selection — does NOT create
// anything and does NOT touch the pending token. The Create modal calls this for a
// separate "Select folder" control, so picking is decoupled from create.
async function pickProjectFolder(ctx) {
  const res = await ctx.dialog.showOpenDialog(ctx.win, { properties: ['openDirectory'] });
  if (res.canceled || !res.filePaths.length) return { canceled: true };
  const dir = res.filePaths[0];
  _pickedFolders.add(dir);
  return { path: dir, isGitRepo: gitcheck.isGitRepo(dir) };
}

// Turn the ALREADY-PICKED folder into a git repo (init + one empty commit) so the
// create flow isn't a dead end on a non-repo folder. Nothing else in the folder is
// touched — nothing is staged.
async function initGitRepo(_ctx, folderPath) {
  const dir = typeof folderPath === 'string' ? folderPath.trim() : '';
  if (!dir) return { ok: false, error: 'No folder selected.' };
  // This is the ONLY handler in the group that WRITES to a renderer-supplied path,
  // so the path must be one the USER chose in the native picker this session — not
  // merely well-formed. Without this, a renderer bug could `git init` any writable
  // directory (the nested guard wouldn't stop $HOME: dirname($HOME) is /Users).
  if (!_pickedFolders.has(dir)) {
    return { ok: false, error: 'That folder was not chosen with the folder picker.' };
  }
  const res = gitcheck.initRepo(dir);
  if (!res.ok) return { ok: false, error: res.error };
  return { ok: true, isGitRepo: gitcheck.isGitRepo(dir) };
}

// Reveal an agent's working folder. Directories only: openPath on a file would run it.
async function openFolder(dir, openPath) {
  try {
    if (!dir || !fs.statSync(dir).isDirectory()) return { ok: false, error: 'Not a folder.' };
  } catch { return { ok: false, error: 'That folder does not exist yet.' }; }
  const error = await openPath(dir);
  return error ? { ok: false, error } : { ok: true };
}

module.exports = { pickFolder, pickProjectFolder, initGitRepo, openFolder };
