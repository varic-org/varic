// Which KIND of build this is: local, uat or production.
//
// A LANE NO LONGER NAMES A SERVER. A build used to bake one (the API and login-page URLs per
// lane); since R730 no build points anywhere. A fresh install asks the designer for the
// address of their Varic server (src/server.ts), the way the desktop app's chooser does, or
// takes it from Chrome policy. So no hostname is needed to build, and none lives here.
//
// What the lane still decides:
//   - the label in the panel header ('LOCAL', 'UAT', none on production), so a bug report
//     names its build;
//   - whether a loopback http server may be chosen (development builds only);
//   - whether test-only options are allowed (refused on production).

export const LANE_NAMES = ['local', 'uat', 'production']
// Customers see no environment chip on the production lane.
const LABELS = { local: 'LOCAL', uat: 'UAT', production: '' }

export function laneNames() {
  return LANE_NAMES.slice()
}

/**
 * The row for `name`. THROWS on an unknown lane rather than falling back — a typo'd
 * VARIC_ENV must fail the build, not quietly produce some other kind of build.
 */
export function resolveEnvironment(name) {
  if (!LANE_NAMES.includes(name)) {
    throw new Error(
      `environments: unknown lane ${JSON.stringify(name)} — expected one of ${laneNames().join(', ')}`,
    )
  }
  return { env: name, label: LABELS[name] }
}
