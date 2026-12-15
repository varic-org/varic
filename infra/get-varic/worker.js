// get.varic.ai: hands out infra/selfhost/install.sh with one release's image digests filled in
// (R679), so `curl -fsSL https://get.varic.ai | sh` installs or updates a self-hosted server.
//
//   GET /             the latest release (KV `latest`: the one production runs)
//   GET /v/0.2.48     that release, promoted or only staged for uat
//   GET /releases.json
//
// The record is the RELEASES KV namespace, written only by pin.py (release.yml's pin and
// promote): every answer is the installer stored for that version, rendered from its own
// commit, so deploying this worker — only when this file changes — never changes a release.

function text(body, status = 200) {
  return new Response(body, {
    status,
    headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'max-age=300' },
  })
}

async function releases(kv) {
  const out = { latest: (await kv.get('latest')) || '', releases: {}, commits: {} }
  let cursor
  do {
    const page = await kv.list({ prefix: 'release/', cursor })
    for (const { name } of page.keys) {
      const version = name.slice('release/'.length)
      const r = await kv.get(name, 'json')
      out.releases[version] = r.images
      out.commits[version] = r.commit
    }
    cursor = page.list_complete ? undefined : page.cursor
  } while (cursor)
  return out
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url)
    if (pathname === '/releases.json') {
      return new Response(JSON.stringify(await releases(env.RELEASES), null, 2), {
        headers: { 'content-type': 'application/json', 'cache-control': 'max-age=300' },
      })
    }
    const m = pathname.match(/^\/v\/(\d+\.\d+\.\d+(?:-uat\.\d+)?)\/?$/)
    if (!m && pathname !== '/' && pathname !== '/install.sh') return text('not found\n', 404)
    const version = m ? m[1] : await env.RELEASES.get('latest')
    const installer = version && (await env.RELEASES.get(`installer/${version}`))
    if (!installer) return text(`echo "varic ${version} is not a released version" >&2; exit 1\n`, 404)
    return text(installer)
  },
}
