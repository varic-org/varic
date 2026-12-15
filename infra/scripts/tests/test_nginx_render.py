"""The nginx config docker-compose.prod.yml serves, rendered by infra/nginx/entrypoint.d/40-varic-site.sh.

R450: one docker-compose.prod.yml and one nginx template render both varic.ai and a
single-domain self-host, differing only by .env.prod values, with no hand edits.

The renderer runs for real (`sh 40-varic-site.sh`) against a temp RENDER_ROOT: nothing here
reads or writes the real /etc or $HOME. The rendered conf.d is parsed and reduced to what a
client can reach: per server block its listens, names, certificates and location paths
(snippets inlined, as nginx does).

VARIC_PROD below is that surface for today's production server, derived with this file's own parser
from origin/main @ d4c69430 (infra/nginx/nginx.conf + control.conf + control-ssl.conf, the
three files the compose mounted), before they were retired into the template + infra/nginx/varic/.
A literal, not a parse of the old files: they no longer exist once this lands, and the varic.ai
routing surface is the contract, not those files' bytes.

The docker class runs the real image's entrypoint and `nginx -t` (skipped without docker).
"""

import glob
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
NGINX = os.path.join(ROOT, 'infra', 'nginx')
SCRIPT = os.path.join(NGINX, 'entrypoint.d', '40-varic-site.sh')
VARIC_EXTRAS = os.path.join(NGINX, 'varic')
EMPTY_EXTRAS = os.path.join(NGINX, 'extras.empty')
TEMPLATES = ('site.conf.template', 'site-http.conf.template', 'site-trial.conf.template')

OTA = (
    '/desktop/',
    # Revalidate by default; only a name carrying its version is cached as immutable.
    # So is a version's own directory, v/<version>/.
    '~ ^/desktop/(v/\\d+\\.\\d+\\.\\d+[^/]*/[^/]+|[^/]*-\\d+\\.\\d+\\.\\d+[^/]*)$',
    # The release list alone is readable cross-origin: a self-hosted server's /download reads it.
    '= /desktop/releases.json',
)
BOX_CHANNEL = ('~ ^/box/(ws|rpc)/', '^~ /llm/')
ACME = ('/.well-known/acme-challenge/', '/')


def app_locations():
    return (
        (
            '/assets/',
            '/',
            '~* ^/api/devtools/(.*stream|setup/capture/)',
            '^~ /api/devtools/runner/',
            '/api/',
            '/admin/',
        )
        + BOX_CHANNEL
        + OTA
        + ('= /box/install.sh', '~ ^/box/(status|restart|uninstall)\\.sh$', '/box/', '/static/')
    )


def app_vhost(domain):
    return {
        (('80',), (domain,), (), ACME),
        (
            ('443', 'ssl'),
            (domain,),
            (
                f'/etc/letsencrypt/live/{domain}/fullchain.pem',
                f'/etc/letsencrypt/live/{domain}/privkey.pem',
            ),
            app_locations(),
        ),
    }


CONTROL_80 = (('80',), ('control.varic.ai',), (), ACME)
CONTROL_443 = (
    ('443', 'ssl'),
    ('control.varic.ai',),
    (
        '/etc/letsencrypt/live/control.varic.ai/fullchain.pem',
        '/etc/letsencrypt/live/control.varic.ai/privkey.pem',
    ),
    ('/', '/ops/', '/api/', '/static/'),
)
VARIC_AI_80 = (('80',), ('varic.ai', 'www.varic.ai'), (), ACME)
VARIC_AI_443 = (
    ('443', 'ssl', 'default_server'),
    ('varic.ai', 'www.varic.ai'),
    ('/etc/letsencrypt/live/varic.ai/fullchain.pem', '/etc/letsencrypt/live/varic.ai/privkey.pem'),
    BOX_CHANNEL + OTA + ('= /download',),
)
APP_VARIC_AI_80 = (('80',), ('app.varic.ai',), (), ACME)  # :443 in test_release_feeds.py
VARIC_PROD = app_vhost('uat.varic.ai') | {CONTROL_80, CONTROL_443, VARIC_AI_80, VARIC_AI_443}
VARIC_PROD |= {APP_VARIC_AI_80}


# ── a minimal nginx parser: enough to walk server/location blocks ──────────────────────────
def tokens(text):
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == '#':
            while i < n and text[i] != '\n':
                i += 1
        elif c in '{};':
            out.append(c)
            i += 1
        elif c in '"\'':
            j = text.index(c, i + 1)
            out.append(text[i + 1 : j])
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '{};':
                j += 1
            out.append(text[i:j])
            i = j
    return out


def parse(text):
    """[(name, args, children-or-None)], `include /etc/nginx/snippets/x` inlined."""
    toks, pos = tokens(text), 0

    def block():
        nonlocal pos
        nodes, words = [], []
        while pos < len(toks):
            t = toks[pos]
            pos += 1
            if t == ';':
                if words[0] == 'include' and words[1].startswith('/etc/nginx/snippets/'):
                    with open(
                        os.path.join(NGINX, 'snippets', os.path.basename(words[1])),
                        encoding='utf-8',
                    ) as fh:
                        nodes.extend(parse(fh.read()))
                else:
                    nodes.append((words[0], tuple(words[1:]), None))
                words = []
            elif t == '{':
                nodes.append((words[0], tuple(words[1:]), block()))
                words = []
            elif t == '}':
                return nodes
            else:
                words.append(t)
        return nodes

    return block()


def locations(nodes):
    out = []
    for name, args, kids in nodes:
        if name == 'location':
            out.append(' '.join(args))
            out.extend(locations(kids))
    return out


def surface(nodes):
    """Every server block as (listen, server_name, certificates, locations)."""
    out = set()
    for name, _, kids in nodes:
        if name != 'server':
            continue

        def get(key, kids=kids):
            return tuple(a for n, args, _ in kids if n == key for a in args)

        out.add(
            (
                get('listen'),
                get('server_name'),
                get('ssl_certificate') + get('ssl_certificate_key'),
                tuple(locations(kids)),
            )
        )
    return out


# ── rendering ──────────────────────────────────────────────────────────────────────────────
def make_root(tmp, extras, certs):
    """A RENDER_ROOT laid out like the container: templates, extras, conf.d, letsencrypt."""
    for d in ('etc/nginx/site-templates', 'etc/nginx/conf.d', 'usr/share/nginx/html'):
        os.makedirs(os.path.join(tmp, d))
    for t in TEMPLATES:
        shutil.copy(os.path.join(NGINX, t), os.path.join(tmp, 'etc/nginx/site-templates', t))
    shutil.copytree(extras, os.path.join(tmp, 'etc/nginx/extras.d'))
    for domain in certs:
        live = os.path.join(tmp, 'etc/letsencrypt/live', domain)
        os.makedirs(live)
        for f in ('fullchain.pem', 'privkey.pem'):
            open(os.path.join(live, f), 'w').close()


def render(test, domain, extras, certs, **env):
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp)
    make_root(tmp, extras, certs)
    r = subprocess.run(
        ['sh', SCRIPT],
        env={
            'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
            'HOME': tmp,
            'RENDER_ROOT': tmp,
            'VARIC_DOMAIN': domain,
            **env,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    test.root = tmp
    nodes = []
    for f in sorted(glob.glob(os.path.join(tmp, 'etc/nginx/conf.d/*.conf'))):
        with open(f, encoding='utf-8') as fh:
            nodes.extend(parse(fh.read()))
    return r, nodes


VARIC_CERTS = ('uat.varic.ai', 'varic.ai', 'control.varic.ai')


class VaricProdRender(unittest.TestCase):
    def test_r450_varic_prod_env_renders_todays_varic_surface(self):
        r, nodes = render(self, 'uat.varic.ai', VARIC_EXTRAS, VARIC_CERTS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(surface(nodes), VARIC_PROD)
        self.assertEqual(
            [(n, a) for n, a, _ in nodes if n != 'server'],
            [
                ('upstream', ('django',)),
                ('upstream', ('boxlink',)),
                ('map', ('$http_upgrade', '$connection_upgrade')),
                ('map', ('$scheme', '$varic_hsts')),
                ('include', ('/etc/nginx/vhosts.d/*.conf',)),
            ],
        )

    def test_r450_an_extras_block_without_its_cert_is_skipped_not_fatal(self):
        r, nodes = render(self, 'uat.varic.ai', VARIC_EXTRAS, ('uat.varic.ai', 'varic.ai'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('skipped control-ssl.conf', r.stderr)
        self.assertEqual(surface(nodes), VARIC_PROD - {CONTROL_443})

    def test_r450_main_site_without_cert_serves_acme_and_tls_pending_only(self):
        r, nodes = render(self, 'uat.varic.ai', VARIC_EXTRAS, ('varic.ai', 'control.varic.ai'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            surface(nodes),
            {
                (('80',), ('uat.varic.ai',), (), ACME),
                CONTROL_80,
                CONTROL_443,
                VARIC_AI_80,
                VARIC_AI_443,
                APP_VARIC_AI_80,
            },
        )


class SelfHostRender(unittest.TestCase):
    def assert_no_varic(self, nodes):
        names = {name for s in surface(nodes) for name in s[1]}
        self.assertFalse({n for n in names if 'varic.ai' in n}, names)

    def test_r450_self_host_with_cert_is_exactly_one_https_app_vhost(self):
        r, nodes = render(self, 'app.example.com', EMPTY_EXTRAS, ('app.example.com',))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(surface(nodes), app_vhost('app.example.com'))
        self.assert_no_varic(nodes)

    def test_r450_self_host_before_cert_is_http_acme_only(self):
        r, nodes = render(self, 'app.example.com', EMPTY_EXTRAS, ())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(surface(nodes), {(('80',), ('app.example.com',), (), ACME)})
        self.assert_no_varic(nodes)

    def test_r450_empty_or_bogus_domain_fails_loudly(self):
        for bad in ('', 'App.Example.com', 'a.com;b', 'x/y'):
            r, _ = render(self, bad, EMPTY_EXTRAS, ())
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertIn('VARIC_DOMAIN', r.stderr)

    def test_r450_config_js_follows_varic_web_operator(self):
        for env, want in (
            ({'VARIC_WEB_OPERATOR': '1'}, 'true'),
            ({}, 'false'),
            ({'VARIC_WEB_OPERATOR': '0'}, 'false'),
        ):
            r, _ = render(self, 'app.example.com', EMPTY_EXTRAS, (), **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.root, 'usr/share/nginx/html/config.js')) as fh:
                self.assertEqual(
                    fh.read(), f'window.__VARIC_CONFIG__ = {{ webOperator: {want} }}\n', env
                )

    def test_r450_templates_carry_only_the_domain_token(self):
        for t in TEMPLATES:
            with open(os.path.join(NGINX, t), encoding='utf-8') as fh:
                body = '\n'.join(
                    line for line in fh.read().splitlines() if not line.lstrip().startswith('#')
                )
            self.assertNotIn('varic.ai', body, t)
            self.assertEqual(body.count('${'), body.count('${VARIC_DOMAIN}'), t)


def docker_ok():
    if not shutil.which('docker'):
        return False
    return subprocess.run(['docker', 'info'], capture_output=True, timeout=30).returncode == 0


@unittest.skipUnless(docker_ok(), 'docker not available')
class NginxAcceptsTheRender(unittest.TestCase):
    """The image's real entrypoint renders, then nginx itself validates (`nginx -t`)."""

    IMAGE = 'nginx:1.25-alpine'  # Dockerfile.web's base

    def run_nginx(self, domain, extras, certs, trial=False, opts=(), command=('nginx', '-t')):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        le = os.path.join(tmp, 'letsencrypt')
        os.makedirs(os.path.join(tmp, 'vhosts.d'))
        for d in certs:
            live = os.path.join(le, 'live', d)
            os.makedirs(live)
            key, crt = os.path.join(live, 'privkey.pem'), os.path.join(live, 'fullchain.pem')
            openssl = f'openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN={d}'.split()
            subprocess.run(
                [*openssl, '-keyout', key, '-out', crt], check=True, capture_output=True, timeout=60
            )
        os.makedirs(le, exist_ok=True)
        vols = [
            f'{SCRIPT}:/docker-entrypoint.d/40-varic-site.sh:ro',
            *(f'{os.path.join(NGINX, t)}:/etc/nginx/site-templates/{t}:ro' for t in TEMPLATES),
            f'{extras}:/etc/nginx/extras.d:ro',
            f'{os.path.join(NGINX, "snippets")}:/etc/nginx/snippets:ro',
            f'{le}:/etc/letsencrypt:ro',
            f'{os.path.join(tmp, "vhosts.d")}:/etc/nginx/vhosts.d:ro',
        ]
        cmd = f'docker run --rm -e VARIC_DOMAIN={domain} --add-host backend:127.0.0.1 --add-host boxlink:127.0.0.1'
        cmd = cmd.split() + (['-e', 'VARIC_TRIAL=1'] if trial else []) + list(opts)
        for v in vols:
            cmd += ['-v', v]
        return subprocess.run(
            cmd + [self.IMAGE, *command], capture_output=True, text=True, timeout=300
        )

    def assert_valid(self, r, template):
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn(f'rendered {template}', out)
        self.assertIn('test is successful', out)

    def test_r450_varic_prod_config_passes_nginx_t(self):
        r = self.run_nginx('uat.varic.ai', VARIC_EXTRAS, VARIC_CERTS)
        self.assert_valid(r, 'site.conf.template')
        for f in ('control.conf', 'control-ssl.conf', 'varic.ai.conf', 'varic.ai-ssl.conf'):
            self.assertIn(f'extra {f}', r.stdout + r.stderr)

    def test_r450_self_host_config_passes_nginx_t_with_and_without_cert(self):
        self.assert_valid(
            self.run_nginx('app.example.com', EMPTY_EXTRAS, ('app.example.com',)),
            'site.conf.template',
        )
        self.assert_valid(
            self.run_nginx('app.example.com', EMPTY_EXTRAS, ()), 'site-http.conf.template'
        )

    def test_r450_no_domain_means_nginx_never_starts(self):
        r = self.run_nginx('', EMPTY_EXTRAS, ())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('VARIC_DOMAIN is empty', r.stdout + r.stderr)
        self.assertNotIn('test is successful', r.stdout + r.stderr)


def compose_ok():
    return (
        docker_ok()
        and subprocess.run(
            ['docker', 'compose', 'version'], capture_output=True, timeout=30
        ).returncode
        == 0
    )


@unittest.skipUnless(compose_ok(), 'docker compose not available')
class ComposeMounts(unittest.TestCase):
    """`docker compose config` resolves nginx's host paths from .env.prod alone."""

    #: the production server's nginx data mounts before the switch (origin/main @ d4c69430), unchanged but
    #: for box-releases: the box bundle now ships inside the web image.
    VARIC_DATA = {
        ('/opt/maestro/desktop-releases', '/usr/share/nginx/desktop'),
        ('/opt/maestro/desktop-public', '/usr/share/nginx/desktop-public'),
        ('/opt/maestro/coming-soon', '/usr/share/nginx/coming-soon'),
        ('/opt/maestro/vhosts.d', '/etc/nginx/vhosts.d'),
        ('/opt/maestro/sites', '/usr/share/nginx/sites'),
        ('/etc/letsencrypt', '/etc/letsencrypt'),
        ('/var/www/certbot', '/var/www/certbot'),
        ('/var/log/nginx', '/var/log/nginx'),
    }
    BASE = 'POSTGRES_DB=x\nPOSTGRES_USER=x\nPOSTGRES_PASSWORD=x\nREDIS_PASSWORD=x\n'

    def config(self, env):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, '.env.prod'), 'w', encoding='utf-8') as fh:
            fh.write(self.BASE + env)
        r = subprocess.run(
            [
                'docker',
                'compose',
                '--project-directory',
                tmp,
                '--env-file',
                os.path.join(tmp, '.env.prod'),
                '-f',
                os.path.join(ROOT, 'docker-compose.prod.yml'),
                'config',
                '--format',
                'json',
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return tmp, r

    def mounts(self, env):
        import json

        tmp, r = self.config(env)
        self.assertEqual(r.returncode, 0, r.stderr)
        nginx = json.loads(r.stdout)['services']['nginx']
        return (
            tmp,
            nginx,
            {(v['source'], v['target']) for v in nginx['volumes'] if v['type'] == 'bind'},
        )

    def test_r450_varic_prod_env_keeps_its_opt_maestro_mounts(self):
        tmp, nginx, got = self.mounts(
            'VARIC_DOMAIN=uat.varic.ai\nVARIC_DATA_DIR=/opt/maestro\nVARIC_NGINX_EXTRAS=./infra/nginx/varic\n'
        )
        self.assertTrue(self.VARIC_DATA <= got, self.VARIC_DATA - got)
        self.assertIn((os.path.join(tmp, 'infra/nginx/varic'), '/etc/nginx/extras.d'), got)
        self.assertEqual(
            nginx['environment'],
            {
                'VARIC_DOMAIN': 'uat.varic.ai',
                'VARIC_WEB_OPERATOR': '',
                'VARIC_TRIAL': '',
                'VARIC_DESKTOP_RELEASES_URL': '',
                'VARIC_DESKTOP_SCHEME': '',
            },
        )

    def test_r450_self_host_env_keeps_everything_inside_the_clone(self):
        tmp, nginx, got = self.mounts('VARIC_DOMAIN=app.example.com\nVARIC_WEB_OPERATOR=1\n')
        self.assertIn((os.path.join(tmp, '.varic-data/nginx-extras'), '/etc/nginx/extras.d'), got)
        self.assertFalse([s for s, _ in got if s.startswith('/opt/')], got)
        self.assertEqual(nginx['environment']['VARIC_WEB_OPERATOR'], '1')

    def test_the_image_runs_without_the_checkout(self):
        # No service mounts a file from the clone; the one repo path left is an extras dir
        # .env.prod may name (varic.ai's). The rest is data, under VARIC_DATA_DIR or the host.
        import json

        tmp, r = self.config('VARIC_DOMAIN=app.example.com\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        repo = [
            (name, v['source'])
            for name, svc in json.loads(r.stdout)['services'].items()
            for v in svc.get('volumes', ())
            if v['type'] == 'bind'
            and v['source'].startswith(os.path.join(tmp, ''))
            and '/.varic-data/' not in v['source']
        ]
        self.assertEqual(repo, [])
        _, _, got = self.mounts('VARIC_DOMAIN=app.example.com\n')
        self.assertFalse(
            [t for _, t in got if t == '/usr/share/nginx/box'], 'the bundle is baked in'
        )

    def test_r450_missing_domain_refuses_to_resolve(self):
        _, r = self.config('')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('set VARIC_DOMAIN in .env.prod', r.stderr)


if __name__ == '__main__':
    unittest.main()
