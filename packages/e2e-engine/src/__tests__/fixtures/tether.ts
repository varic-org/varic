import { tmpdir } from 'node:os'
import { Boot } from '../../boot.ts'

// A worker stand-in: boots a child that obeys the tether, prints the child's pid, then hangs.
const child = `process.stdin.on('end', () => process.exit(0)).resume(); setInterval(() => {}, 1e6); console.log('READY ' + process.pid)`
const boot = new Boot(['node', '-e', child], process.env, tmpdir(), tmpdir())
boot.ready('^READY (?<pid>\\d+)$', 10).then((g) => console.log(`CHILD ${g.pid}`))
setInterval(() => {}, 1e6)
