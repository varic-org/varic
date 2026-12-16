// Varic's MongoDB probe — two questions the hosted server cannot answer for us.
//
//   probe.mjs check   what may the user in MDB_URI do: connectionStatus {showPrivileges}, plus
//                     listDatabases, which tells "no access control" (it answers) from "not
//                     signed in" (code 13) — connectionStatus reads the same for both.
//   probe.mjs srv     the SRV targets and TXT options of VARIC_SRV_HOST (mongodb+srv), so
//                     Varic, not the driver, decides which hosts a cloud project reaches.
//
// Run by services/integrations/hosted/mongodb.py with the same Node as the server and
// NODE_PATH at the package's node_modules (the server's own `mongodb` driver, no second copy).
// The connection string arrives in the environment, never in argv. One JSON line on stdout;
// a failure is {"error"} with exit code 1.
import { createRequire } from 'node:module'
import { promises as dns } from 'node:dns'
import path from 'node:path'

const say = (o) => process.stdout.write(JSON.stringify(o) + '\n')

async function srv() {
  const host = process.env.VARIC_SRV_HOST
  const records = await dns.resolveSrv(`_mongodb._tcp.${host}`)
  let txt = []
  try {
    txt = (await dns.resolveTxt(host)).map((parts) => parts.join(''))
  } catch (e) {
    if (e.code !== 'ENODATA' && e.code !== 'ENOTFOUND') throw e
  }
  say({ srv: records.map((r) => ({ name: r.name, port: r.port })), txt })
}

async function check() {
  const modules = process.env.NODE_PATH.split(path.delimiter)[0]
  const { MongoClient } = createRequire(path.join(modules, 'noop.js'))('mongodb')
  const client = new MongoClient(process.env.MDB_URI, { serverSelectionTimeoutMS: 8000 })
  try {
    await client.connect()
    const admin = client.db('admin')
    const status = await admin.command({ connectionStatus: 1, showPrivileges: true })
    let listDatabases = 'ok'
    try {
      await admin.command({ listDatabases: 1, nameOnly: true })
    } catch (e) {
      listDatabases = e.code ?? 'error'
    }
    const info = status.authInfo || {}
    say({
      users: info.authenticatedUsers || [],
      privileges: (info.authenticatedUserPrivileges || []).map((p) => ({
        resource: p.resource,
        actions: p.actions,
      })),
      listDatabases,
    })
  } finally {
    await client.close()
  }
}

try {
  await (process.argv[2] === 'srv' ? srv() : check())
} catch (e) {
  say({ error: String(e?.message || e), code: e?.code ?? null, name: e?.name ?? null })
  process.exitCode = 1
}
