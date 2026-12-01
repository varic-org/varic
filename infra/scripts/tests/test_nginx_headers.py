"""Security headers reach every route, and port 80 redirects to the domain, never to $host.

nginx inherits `add_header` into a block only when that block has none of its own, so one
`add_header Cache-Control` in a location silently drops X-Frame-Options & co. for that route.
The hermetic half walks the rendered config with nginx's inheritance rule; the docker half
serves the real render and curls each route.

    python3 -m unittest test_nginx_headers -v   (from infra/scripts/tests)
"""

import re
import subprocess
import time
import unittest

import test_nginx_render as n

SECURITY = {'X-Frame-Options', 'X-Content-Type-Options', 'Referrer-Policy'}
HSTS = 'Strict-Transport-Security'
HSTS_VALUE = 'max-age=31536000; includeSubDomains'
TRIAL_IP = '203.0.113.7'  # TEST-NET-3: documentation only
DOMAIN = 'app.example.com'


def own_headers(kids):
    return {args[0] for name, args, _ in kids if name == 'add_header'}


def effective(kids, inherited, path=''):
    """{location: add_header names in effect}, applying nginx's all-or-nothing inheritance."""
    out = {}
    for name, args, sub in kids:
        if name == 'location':
            loc = ' '.join(args)
            got = own_headers(sub) or inherited
            out[loc] = got
            out.update(effective(sub, got, loc))
    return out


def servers(nodes, port):
    return [
        k
        for name, _, k in nodes
        if name == 'server' and any(nn == 'listen' and a[0] == port for nn, a, _ in k)
    ]


def hsts_maps(nodes):
    return [kids for name, args, kids in nodes if name == 'map' and args[1] == '$varic_hsts']


class HeadersOnEveryRoute(unittest.TestCase):
    def assert_every_route(self, server, want):
        got = effective(server, own_headers(server))
        self.assertTrue(got)
        missing = {loc: sorted(want - h) for loc, h in got.items() if not want <= h}
        self.assertEqual(missing, {})

    def test_https_app_vhost_sends_all_four_on_every_route(self):
        r, nodes = n.render(self, DOMAIN, n.EMPTY_EXTRAS, (DOMAIN,))
        self.assertEqual(r.returncode, 0, r.stderr)
        (app,) = servers(nodes, '443')
        self.assert_every_route(app, SECURITY | {HSTS})

    def test_varic_extras_https_vhosts_send_all_four_on_every_route(self):
        r, nodes = n.render(self, 'uat.varic.ai', n.VARIC_EXTRAS, n.VARIC_CERTS)
        self.assertEqual(r.returncode, 0, r.stderr)
        https = servers(nodes, '443')
        self.assertEqual(len(https), 3)
        for s in https:
            self.assert_every_route(s, SECURITY | {HSTS})

    def test_trial_sends_the_three_on_every_route(self):
        r, nodes = n.render(self, TRIAL_IP, n.EMPTY_EXTRAS, (), VARIC_TRIAL='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        (trial,) = servers(nodes, '80')
        self.assert_every_route(trial, SECURITY)

    def test_hsts_value_is_https_only_in_every_render(self):
        # HSTS rides $varic_hsts: the value over https, "" (header omitted) over plain HTTP.
        # Every template defines the map, so a snippet using it never fails `nginx -t`.
        for args, extras, certs, env in (
            (DOMAIN, n.EMPTY_EXTRAS, (DOMAIN,), {}),
            (DOMAIN, n.EMPTY_EXTRAS, (), {}),
            (TRIAL_IP, n.EMPTY_EXTRAS, (), {'VARIC_TRIAL': '1'}),
            ('uat.varic.ai', n.VARIC_EXTRAS, ('varic.ai', 'control.varic.ai'), {}),
        ):
            r, nodes = n.render(self, args, extras, certs, **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            (m,) = hsts_maps(nodes)
            self.assertEqual(
                {(nm, a) for nm, a, _ in m}, {('https', (HSTS_VALUE,)), ('default', ('',))}
            )

    def test_port_80_redirects_to_the_domain_not_the_host_header(self):
        r, nodes = n.render(self, DOMAIN, n.EMPTY_EXTRAS, (DOMAIN,))
        self.assertEqual(r.returncode, 0, r.stderr)
        (http,) = servers(nodes, '80')
        returns = [
            a
            for name, args, kids in http
            if name == 'location' and args == ('/',)
            for nn, a, _ in kids
            if nn == 'return'
        ]
        self.assertEqual(returns, [('301', f'https://{DOMAIN}$request_uri')])


class SiteRulesAreTheWebsites(unittest.TestCase):
    """varic.ai's block is a shell: the site's own rules come from the website repo's file."""

    def test_the_block_includes_the_websites_rules_and_defines_none_itself(self):
        r, nodes = n.render(self, 'uat.varic.ai', n.VARIC_EXTRAS, n.VARIC_CERTS)
        self.assertEqual(r.returncode, 0, r.stderr)
        (site,) = [
            s
            for s in servers(nodes, '443')
            if ('server_name', ('varic.ai', 'www.varic.ai'), None) in s
        ]
        # A subdirectory: the http-level include takes vhosts.d/*.conf as whole server blocks.
        self.assertIn(('include', ('/etc/nginx/vhosts.d/varic.ai/*.conf',), None), site)
        # No file there: the coming-soon page, never nginx's own default root.
        self.assertIn(('root', ('/usr/share/nginx/coming-soon',), None), site)
        # The pages' own rules (and the www redirect in them) are not the monorepo's to carry.
        own = [' '.join(a) for name, a, _ in site if name == 'location']
        self.assertNotIn('/', own)
        self.assertEqual([name for name, _, _ in site if name == 'if'], [])


class OtaCacheRule(unittest.TestCase):
    """Only what never changes is cached as immutable: a versioned name, or anything under v/<version>/."""

    def test_versioned_paths_are_immutable_and_latest_names_revalidate(self):
        with open(f'{n.NGINX}/snippets/desktop-ota.conf', encoding='utf-8') as fh:
            (ota,) = [kids for name, args, kids in n.parse(fh.read()) if args == ('/desktop/',)]
        (rule,) = [args for name, args, kids in ota if name == 'location' and args[0] == '~']
        immutable = re.compile(rule[1])
        for path in (
            '/desktop/varic-0.2.47-arm64.dmg',
            '/desktop/ui-0.2.47.tar.gz',
            '/desktop/v/0.2.47/varic-0.2.47-x64-setup.exe',
            '/desktop/v/0.2.47/shell-manifest.json',
            '/desktop/v/0.3.0-rc.1/shell-manifest.json',
        ):
            self.assertTrue(immutable.match(path), path)
        for path in (
            '/desktop/varic-arm64.dmg',
            '/desktop/shell-manifest.json',
            '/desktop/version.json',
            '/desktop/releases.json',
            '/desktop/versions.html',
            '/desktop/v/latest/shell-manifest.json',
            '/desktop/v/0.2.47/',
            '/desktop/v/0.2.47/sub/x',
        ):
            self.assertFalse(immutable.match(path), path)


ROUTES = (
    '/',
    '/download',
    '/desktop/releases.json',
    '/assets/x',
    '/api/x/',
    '/box/install.sh',
    '/desktop/varic-1.2.3-arm64.dmg',
    '/desktop/v/1.2.3/shell-manifest.json',
)


@unittest.skipUnless(n.docker_ok(), 'docker not available')
class ServedHeaders(unittest.TestCase):
    """The real image serves the render (TLS on a throwaway self-signed cert); curl each route.

    The upstreams point at a closed port, so proxied routes answer 502 — which still has to
    carry the headers: they are `always`.
    """

    IMAGE = n.NginxAcceptsTheRender.IMAGE
    run_nginx = n.NginxAcceptsTheRender.run_nginx

    def serve(self, domain, certs, trial=False):
        r = self.run_nginx(
            domain,
            n.EMPTY_EXTRAS,
            certs,
            trial=trial,
            opts=['-d', '-p', '127.0.0.1::80', '-p', '127.0.0.1::443'],
            command=['nginx', '-g', 'daemon off;'],
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        cid = r.stdout.strip()
        self.addCleanup(subprocess.run, ['docker', 'rm', '-f', cid], capture_output=True)

        def port(p):
            out = subprocess.run(
                ['docker', 'port', cid, p], capture_output=True, text=True, check=True
            ).stdout
            return out.splitlines()[0].rsplit(':', 1)[1]

        self.http = port('80')
        self.https = port('443')
        for _ in range(50):
            if self.curl(f'http://127.0.0.1:{self.http}/').returncode == 0:
                return
            time.sleep(0.2)
        logs = subprocess.run(['docker', 'logs', cid], capture_output=True, text=True)
        self.fail(logs.stdout + logs.stderr)

    def curl(self, url, *extra):
        return subprocess.run(
            ['curl', '-sk', '-o', '/dev/null', '-D', '-', '--max-time', '10', *extra, url],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def headers(self, url, *extra):
        r = self.curl(url, *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = {}
        for line in r.stdout.splitlines()[1:]:
            k, _, v = line.partition(':')
            out[k.strip().lower()] = v.strip()
        return out

    def test_https_every_route_carries_all_four(self):
        self.serve(DOMAIN, (DOMAIN,))
        resolve = ['--resolve', f'{DOMAIN}:{self.https}:127.0.0.1']
        for path in ROUTES:
            got = self.headers(f'https://{DOMAIN}:{self.https}{path}', *resolve)
            self.assertEqual(got.get('x-frame-options'), 'SAMEORIGIN', path)
            self.assertEqual(got.get('x-content-type-options'), 'nosniff', path)
            self.assertEqual(got.get('referrer-policy'), 'strict-origin-when-cross-origin', path)
            self.assertEqual(got.get(HSTS.lower()), HSTS_VALUE, path)
        self.assertEqual(
            self.headers(f'https://{DOMAIN}:{self.https}/', *resolve).get('cache-control'),
            'no-cache',
        )
        cors = 'access-control-allow-origin'
        self.assertEqual(
            self.headers(f'https://{DOMAIN}:{self.https}/desktop/releases.json', *resolve).get(
                cors
            ),
            '*',
        )
        self.assertNotIn(
            cors, self.headers(f'https://{DOMAIN}:{self.https}/desktop/version.json', *resolve)
        )

    def test_http_on_the_ip_redirects_to_the_domain(self):
        self.serve(DOMAIN, (DOMAIN,))
        got = self.headers(f'http://127.0.0.1:{self.http}/x?y=1')
        self.assertEqual(got.get('location'), f'https://{DOMAIN}/x?y=1')

    def test_trial_sends_the_three_and_never_hsts(self):
        self.serve(TRIAL_IP, (), trial=True)
        for path in ROUTES:
            got = self.headers(f'http://127.0.0.1:{self.http}{path}')
            self.assertTrue({h.lower() for h in SECURITY} <= set(got), (path, got))
            self.assertNotIn(HSTS.lower(), got, path)


if __name__ == '__main__':
    unittest.main()
