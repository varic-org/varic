// get.varic.ai: hands out infra/selfhost/install.sh with one release's image digests filled in
// (R679), so `curl -fsSL https://get.varic.ai | sh` installs or updates a self-hosted server.
//
//   GET /             the latest release (releases.json "latest")
//   GET /v/0.2.48     that release
//   GET /releases.json
//
// A new release: python3 infra/get-varic/pin.py pin <version> (needs a ghcr.io login while the
// images are private), commit releases.json, then from infra/get-varic: npx wrangler deploy.
// pin.py's render() is the same substitution, for testing a release without this worker.

import INSTALL from '../selfhost/install.sh'
import RELEASES from './releases.json'

const MARK = '# @@VARIC_RELEASE@@'

// One line per image, as pin.py pin_line() writes it.
export function render(script, version, release) {
  const pins = Object.entries(release).map(([n, img]) => {
    const extra = Object.entries(img.platforms || {}).flatMap(([arch, p]) => [
      `${arch}.layers=${p.layers}`,
      `${arch}.id=${p.ids.join(',')}`,
    ])
    return [n, img.repo, img.tag, img.digest, ...extra].join(' ')
  })
  return script.replace(MARK, () => `VARIC_VERSION='${version}'\nVARIC_PINS='${pins.join('\n')}'`)
}

function text(body, status = 200) {
  return new Response(body, {
    status,
    headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'max-age=300' },
  })
}

export default {
  async fetch(request) {
    const { pathname } = new URL(request.url)
    if (pathname === '/releases.json') {
      return new Response(JSON.stringify(RELEASES, null, 2), {
        headers: { 'content-type': 'application/json', 'cache-control': 'max-age=300' },
      })
    }
    let version = RELEASES.latest
    const m = pathname.match(/^\/v\/(\d+\.\d+\.\d+)\/?$/)
    if (m) version = m[1]
    else if (pathname !== '/' && pathname !== '/install.sh') return text('not found\n', 404)
    const release = RELEASES.releases[version]
    if (!release) return text(`echo "varic ${version} is not a released version" >&2; exit 1\n`, 404)
    return text(render(INSTALL, version, release))
  },
}
