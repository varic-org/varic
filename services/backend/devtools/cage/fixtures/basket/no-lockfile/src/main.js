// No committed lockfile → install_cmd() picks `npm install` (not `npm ci`), which succeeds, so
// this boots and renders → `ok`. See the FINDING in the fixtures README: the design prose
// implies no-lockfile should honest-fail `install_failed`, but the code does not make it so.
document.querySelector('#app').innerHTML =
  '<main><h1>no-lockfile booted</h1><p>Installed via `npm install` (no lock present).</p></main>';
