/**
 * WHICH BUILD THIS IS — and no longer where it points.
 *
 * A build used to bake a default server (one per lane). It does not any more: every install
 * starts with NO server, and the designer types the address of the Varic server they use
 * (R730, src/server.ts). The lane only says what kind of build this is.
 */
declare const __VARIC_LANE__: string

/**
 * The lane's human label — 'LOCAL', 'UAT', or '' for production, straight off
 * `environments.mjs`. Production is deliberately empty: a customer sees no environment chip.
 *
 * SHOWN IN THE PANEL, and that is the whole point. A test build is a zip people load
 * unpacked, with no auto-update and nothing else that can answer "which build is this?" when
 * a tester reports something. The Chrome Web Store build is production: no chip.
 */
export const LANE_LABEL = typeof __VARIC_LANE__ === 'string' ? __VARIC_LANE__ : ''
