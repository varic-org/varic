"""Which version setup follows when deploy files and version files disagree (R745).

python3 -m unittest setup_core.tests.test_runtimes_deploy_policy -v
"""

import unittest

from setup_core import runtimes
from setup_core import runtimes_deploy as d
from setup_core import runtimes_deploy_policy as p
from setup_core.tests.test_runtimes_deploy import tree

#: The incident, both branches. `master` (the default): what production runs.
MASTER = {
    'runtime.txt': 'python-3.11.14\n',
    'requirements.txt': 'Django==4.2.16\npandas==1.5.3\nsoundfile==0.12.1\n',
    'manage.py': '',
    'frontend/.nvmrc': '20.19.6\n',
    'frontend/package.json': '{"name": "web"}',
    'mise.toml': '[tools]\nnode = "20.19.6"\n',
    'Dockerfile': (
        'FROM python:3.11-slim-trixie\n'
        'RUN apt-get update && apt-get install -y build-essential libpq-dev libsndfile1 \\\n'
        '    && rm -rf /var/lib/apt/lists/*\n'
    ),
    'Aptfile': 'libsndfile1\nffmpeg\n',
    '.github/workflows/deploy-production.yml': (
        'jobs:\n  d:\n    steps:\n      - uses: actions/setup-python@v5\n        with:\n'
        "          python-version: '3.11'\n"
    ),
    '.github/workflows/tests.yml': (
        'jobs:\n  t:\n    steps:\n      - uses: actions/setup-node@v4\n        with:\n'
        '          node-version: 20\n'
    ),
}
#: `main`, stale since 2025-01-27: what Varic set up by mistake.
MAIN = {
    'runtime.txt': 'python-3.9.5\n',
    'requirements.txt': 'Django==3.2\npandas==1.2.3\n',
    'manage.py': '',
    'frontend/.nvmrc': '18\n',
    'frontend/package.json': '{"name": "web"}',
}


def needs(files: dict) -> dict:
    root = tree(files)
    return {n.lang: n for n in p.apply(runtimes.detect(root), d.gather(root))}


class PrecedenceTest(unittest.TestCase):
    def test_master_pins_agree_with_production_and_stay(self):
        got = needs(MASTER)
        self.assertEqual((got['python'].spec, got['python'].source), ('3.11.14', 'runtime.txt'))
        self.assertEqual(got['node'].spec, '20.19.6')
        self.assertNotIn('production', got['python'].note)

    def test_stale_main_has_no_deploy_files_so_its_pins_stand(self):
        got = needs(MAIN)
        self.assertEqual(got['python'].spec, '3.9.5')
        self.assertEqual(got['node'].spec, '18')

    def test_production_dockerfile_beats_a_stale_runtime_txt(self):
        files = {**MASTER, 'runtime.txt': 'python-3.9.5\n'}
        explicit = needs(files)['python']
        self.assertEqual(explicit.source, '.github/workflows/deploy-production.yml')
        del files['.github/workflows/deploy-production.yml']
        got = needs(files)['python']
        self.assertEqual((got.spec, got.kind, got.source), ('3.11', 'prefix', 'Dockerfile'))
        self.assertIn(
            '`runtime.txt` says 3.9.5, the production `Dockerfile` uses '
            '`python:3.11-slim-trixie`; using 3.11',
            got.note,
        )

    def test_an_explicit_production_file_outranks_an_unqualified_one(self):
        files = {
            'runtime.txt': 'python-3.9.5\n',
            'Dockerfile': 'FROM python:3.10\n',
            'compose/production/Dockerfile': 'FROM python:3.12-slim\n',
        }
        got = needs(files)['python']
        self.assertEqual((got.spec, got.source), ('3.12', 'compose/production/Dockerfile'))

    def test_ci_staging_and_dev_never_override_a_pin(self):
        files = {
            'runtime.txt': 'python-3.9.5\n',
            'Dockerfile.staging': 'FROM python:3.12\n',
            'docker/Dockerfile.dev': 'FROM python:3.12\n',
            '.github/workflows/ci.yml': "      python-version: '3.12'\n",
        }
        self.assertEqual(needs(files)['python'].spec, '3.9.5')

    def test_same_minor_other_patch_keeps_the_pin(self):
        got = needs({'runtime.txt': 'python-3.11.9\n', 'Dockerfile': 'FROM python:3.11.4\n'})
        self.assertEqual(got['python'].spec, '3.11.9')

    def test_no_pin_is_filled_from_evidence_and_disclosed(self):
        got = needs({'requirements.txt': 'x', '.github/workflows/ci.yml': (
            "      python-version: '3.10'\n")})['python']  # fmt: skip
        self.assertEqual((got.spec, got.source), ('3.10', '.github/workflows/ci.yml'))
        self.assertIn('No version file names Python', got.note)

    def test_a_range_is_replaced_by_production(self):
        got = needs({'pyproject.toml': '[project]\nrequires-python = ">=3.9"\n',
                     'Dockerfile': 'FROM python:3.11\n'})['python']  # fmt: skip
        self.assertEqual(got.spec, '3.11')
        self.assertIn('using 3.11', got.note)

    def test_a_language_is_added_only_from_production_evidence(self):
        ci_only = needs({'requirements.txt': 'x', '.github/workflows/lint.yml': (
            '      node-version: 20\n')})  # fmt: skip
        self.assertNotIn('node', ci_only)
        prod = needs(
            {'requirements.txt': 'x', 'Dockerfile': 'FROM node:20 AS fe\nFROM python:3.11\n'}
        )
        self.assertEqual(prod['node'].spec, '20')

    def test_java_vendor_comes_from_the_image(self):
        got = needs({'pom.xml': '<project/>', 'Dockerfile': 'FROM amazoncorretto:21\n'})['java']
        self.assertEqual((got.spec, got.vendor), ('21', 'corretto'))

    def test_nothing_declared_keeps_todays_behaviour(self):
        self.assertEqual(needs({'README.md': 'x'}), {})

    def test_agrees(self):
        need = runtimes.Need('node', 'lts', 'channel', '.nvmrc')
        self.assertTrue(p.agrees(need, '20'))
        self.assertFalse(p.agrees(runtimes.Need('python', '3.9.5', 'exact', 'x'), '3.11'))
        self.assertTrue(p.agrees(runtimes.Need('python', '3', 'prefix', 'x'), '3.11'))


class DifferencesTest(unittest.TestCase):
    AMD = {
        'Dockerfile': 'FROM --platform=linux/amd64 python:3.11\nRUN apt-get install -y libsndfile1\n'
    }

    def test_arch_os_and_packages(self):
        ev = d.gather(tree(self.AMD))
        got = p.differences(ev, {'arch': 'arm64', 'os': 'macOS'})
        self.assertEqual(got[0], 'production runs on amd64 (`--platform=linux/amd64` in '
                                 '`Dockerfile`); this machine is arm64')  # fmt: skip
        self.assertEqual(got[1], 'production runs Linux (`Dockerfile`); this is macOS')
        self.assertIn('libsndfile1', got[2])
        self.assertEqual(p.differences(ev, {'arch': 'amd64', 'os': 'Linux'})[0][:31],
                         'production installs system pack')  # fmt: skip

    def test_amd64_artifact_url_pins_arch(self):
        ev = d.gather(
            tree({'Dockerfile': 'FROM python:3.11\nRUN curl -LO https://x/y/ffmpeg-amd64.tar.xz\n'})
        )
        self.assertEqual(p.prod_arch(ev)[0], 'amd64')
        self.assertIn('ffmpeg-amd64.tar.xz', p.differences(ev, {'arch': 'arm64', 'os': 'Linux'})[0])

    def test_facts_block_names_packages_not_installed_here(self):
        root = tree(MASTER)
        block = p.facts_block(d.gather(root), {'arch': 'arm64', 'os': 'Linux', 'plane': 'cage'})
        self.assertIn('## How production runs this', block)
        self.assertIn('`Dockerfile` (default): `python:3.11-slim-trixie` -> Python 3.11', block)
        self.assertIn('build-essential, libpq-dev, libsndfile1, ffmpeg', block)
        self.assertIn('NOT installed here', block)
        self.assertEqual(p.facts_block(d.gather(tree({'README.md': ''})), {}), '')

    def test_production_line(self):
        ev = d.gather(tree({**MASTER, 'Procfile': 'web: gunicorn app.wsgi\n'}))
        line = p.production(ev)
        self.assertIn('`python:3.11-slim-trixie` (`Dockerfile`)', line)
        self.assertIn('Procfile `web: gunicorn app.wsgi`', line)

    def test_here(self):
        self.assertEqual(p.here('cage')['os'], 'Linux')
        self.assertIn(p.here()['arch'], ('arm64', 'amd64'))


if __name__ == '__main__':
    unittest.main()
