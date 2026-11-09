"""Trial mode's nginx (VARIC_TRIAL=1, `install.sh --trial`): the whole app over plain HTTP
on the server's IP, rendered by the same 40-varic-site.sh test_nginx_render.py runs, and the
proof that the HTTPS render did not move when its body became the shared snippets/app-site.conf.
"""

import os
import unittest

import test_nginx_render as n

TRIAL_IP = '203.0.113.7'  # TEST-NET-3: documentation only
EMPTY_EXTRAS, NGINX, ROOT, render, surface = n.EMPTY_EXTRAS, n.NGINX, n.ROOT, n.render, n.surface


def headers(nodes):
    """Every add_header name anywhere under these nodes (snippets already inlined)."""
    out = set()
    for name, args, kids in nodes:
        if name == 'add_header':
            out.add(args[0])
        if kids:
            out |= headers(kids)
    return out


def hsts_values(nodes):
    out = set()
    for name, args, kids in nodes:
        if name == 'add_header' and args[0] == 'Strict-Transport-Security':
            out.add(args[1])
        if kids:
            out |= hsts_values(kids)
    return out


def server(nodes, port):
    (kids,) = [
        k
        for name, _, k in nodes
        if name == 'server' and any(nn == 'listen' and a[0] == port for nn, a, _ in k)
    ]
    return kids


class HttpsUnchanged(unittest.TestCase):
    def test_r450_https_vhost_still_sends_hsts(self):
        r, nodes = render(self, 'app.example.com', EMPTY_EXTRAS, ('app.example.com',))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Strict-Transport-Security', headers(server(nodes, '443')))
        self.assertIn('X-Frame-Options', headers(server(nodes, '443')))

    def test_config_js_without_trial_is_byte_identical(self):
        for env in ({}, {'VARIC_TRIAL': ''}, {'VARIC_TRIAL': '0'}):
            r, _ = render(self, 'app.example.com', EMPTY_EXTRAS, (), VARIC_WEB_OPERATOR='1', **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.root, 'usr/share/nginx/html/config.js')) as fh:
                self.assertEqual(
                    fh.read(), 'window.__VARIC_CONFIG__ = { webOperator: true }\n', env
                )


class TrialRender(unittest.TestCase):
    """VARIC_TRIAL=1 (install.sh --trial): the whole app over plain HTTP on the server's IP."""

    def test_trial_serves_the_whole_app_over_http_on_the_ip(self):
        r, nodes = render(self, TRIAL_IP, EMPTY_EXTRAS, (), VARIC_TRIAL='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('rendered site-trial.conf.template', r.stdout)
        self.assertIn('NOT SECURE', r.stderr)
        self.assertEqual(
            surface(nodes),
            {(('80',), (TRIAL_IP,), (), ('/.well-known/acme-challenge/',) + n.app_locations())},
        )

    def test_trial_never_sends_hsts_and_keeps_the_other_security_headers(self):
        # HSTS only via $varic_hsts, "" over http (test_nginx_headers; served check there too).
        _, nodes = render(self, TRIAL_IP, EMPTY_EXTRAS, (), VARIC_TRIAL='1')
        got = headers(nodes)
        self.assertEqual(hsts_values(nodes), {'$varic_hsts'})
        self.assertTrue(
            {'X-Frame-Options', 'X-Content-Type-Options', 'Referrer-Policy'} <= got, got
        )

    def test_trial_wins_over_a_certificate(self):
        r, nodes = render(
            self, 'app.example.com', EMPTY_EXTRAS, ('app.example.com',), VARIC_TRIAL='1'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({s[0] for s in surface(nodes)}, {('80',)})

    def test_trial_config_js_tells_the_app_to_show_its_banner(self):
        for env, want in (({'VARIC_WEB_OPERATOR': '1'}, 'true'), ({}, 'false')):
            r, _ = render(self, TRIAL_IP, EMPTY_EXTRAS, (), VARIC_TRIAL='1', **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(self.root, 'usr/share/nginx/html/config.js')) as fh:
                self.assertEqual(
                    fh.read(), f'window.__VARIC_CONFIG__ = {{ webOperator: {want}, trial: true }}\n'
                )

    def test_the_https_and_trial_vhosts_serve_one_shared_app_body(self):
        for t in ('site.conf.template', 'site-trial.conf.template'):
            with open(os.path.join(NGINX, t), encoding='utf-8') as fh:
                self.assertIn('include /etc/nginx/snippets/app-site.conf;', fh.read(), t)
        with open(os.path.join(ROOT, 'Dockerfile.web'), encoding='utf-8') as fh:
            self.assertIn('infra/nginx/site-trial.conf.template', fh.read())


@unittest.skipUnless(n.docker_ok(), 'docker not available')
class TrialNginxT(unittest.TestCase):
    IMAGE = n.NginxAcceptsTheRender.IMAGE
    run_nginx = n.NginxAcceptsTheRender.run_nginx
    assert_valid = n.NginxAcceptsTheRender.assert_valid

    def test_trial_config_passes_nginx_t(self):
        self.assert_valid(
            self.run_nginx(TRIAL_IP, EMPTY_EXTRAS, (), trial=True), 'site-trial.conf.template'
        )


if __name__ == '__main__':
    unittest.main()
