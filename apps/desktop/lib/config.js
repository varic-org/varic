// App-level config (`<appDir>/config.json`). Projects, credentials and everything else live
// in the backend's database; what is left here is the debug toggle.
const fs = require('fs');
const path = require('path');

const FILE = 'config.json';
const DEFAULTS = { debug: false };

function configPath(dir) {
  return path.join(dir, FILE);
}

function loadConfig(dir) {
  const p = configPath(dir);
  if (!fs.existsSync(p)) return null;
  return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(p, 'utf8')) };
}

// Persist the debug flag, preserving every other field. Works with no prior config.
// Takes effect on the NEXT (re)start: the runners are spawned with VARIC_DEBUG=1.
function setDebug(dir, enabled) {
  const merged = { ...(loadConfig(dir) || DEFAULTS), debug: !!enabled };
  fs.mkdirSync(dir, { recursive: true });
  const p = configPath(dir);
  const tmp = p + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(merged, null, 2), { mode: 0o600 });
  fs.renameSync(tmp, p);
  return merged;
}

module.exports = { configPath, loadConfig, setDebug, DEFAULTS };
