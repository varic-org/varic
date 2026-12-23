// App-level config (`<appDir>/config.json`). Projects, credentials and everything else live
// in the backend's database; what is left here is the debug toggle and what this computer
// remembers of the invitations to bring a team (`teamNudge`).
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

// Persist `fields`, preserving every other one. Works with no prior config.
function save(dir, fields) {
  const merged = { ...(loadConfig(dir) || DEFAULTS), ...fields };
  fs.mkdirSync(dir, { recursive: true });
  const p = configPath(dir);
  const tmp = p + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(merged, null, 2), { mode: 0o600 });
  fs.renameSync(tmp, p);
  return merged;
}

// Takes effect on the NEXT (re)start: the box agents are spawned with VARIC_DEBUG=1.
const setDebug = (dir, enabled) => save(dir, { debug: !!enabled });

// The page's own record (components/TeamNudge/schedule.ts): its known fields, of their types.
const NUDGE = { first: 'number', shown: 'number', closed: 'number', later: 'number', never: 'boolean', joined: 'boolean' };
function setTeamNudge(dir, state) {
  const given = state && typeof state === 'object' ? state : {};
  const teamNudge = Object.fromEntries(Object.entries(NUDGE).filter(([k, type]) => typeof given[k] === type).map(([k]) => [k, given[k]]));
  return save(dir, { teamNudge });
}

module.exports = { configPath, loadConfig, setDebug, setTeamNudge, DEFAULTS };
