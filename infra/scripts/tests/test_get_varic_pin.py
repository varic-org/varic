"""get.varic.ai's record (infra/get-varic/pin.py) is a KV namespace, never the worker bundle:
uat stages, production promotes, and every version is served the installer of its own commit.

- `pin` writes a version's installer (rendered from the checkout it runs in) and its record with
  the commit, without moving `latest`, and refuses an already-pinned version unless republish;
- `promote` moves `latest` and refuses a version not pinned;
- `seed-from-live` copies the live record once, byte for byte, and refuses a non-empty KV or a
  live answer that is not that version's;
- the worker reads only KV, and a placeholder namespace id fails closed.

Hermetic: images and the network are stubbed; `wrangler` is a fake on PATH over a directory.

    python3 -m unittest discover -s infra/scripts/tests -p test_get_varic_pin.py -v
"""

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shlex
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[3]
WORKER = (ROOT / 'infra/get-varic/worker.js').read_text()
TEMPLATE = '#!/bin/sh\n# @@VARIC_RELEASE@@\necho from {}\n'
# `wrangler kv key list|get|put ... --binding RELEASES --remote`, one file per key under $KV.
FAKE = r"""#!/usr/bin/env python3
import json, os, pathlib, sys
a = sys.argv[1:]
assert a[:2] == ['kv', 'key'] and a[-3:] == ['--binding', 'RELEASES', '--remote'], a
kv = pathlib.Path(os.environ['KV'])
op, rest = a[2], a[3:-3]
if op == 'list':
    keys = sorted(p.name.replace('%', '/') for p in kv.iterdir())
    print(json.dumps([{'name': k} for k in keys if k.startswith(rest[1] if rest else '')]))
elif op == 'get':
    sys.stdout.write((kv / rest[0].replace('/', '%')).read_text())
elif op == 'put':
    (kv / rest[0].replace('/', '%')).write_text(pathlib.Path(rest[2]).read_text())
"""


class GetVaricPin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = pathlib.Path(tmp.name)
        spec = importlib.util.spec_from_file_location('pin', ROOT / 'infra/get-varic/pin.py')
        self.pin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pin)
        self.pin.HERE = d
        (d / 'wrangler.jsonc').write_text('{"kv_namespaces": [{"id": "abc"}]}')
        self.pin.INSTALL = d / 'install.sh'
        self.pin.INSTALL.write_text(TEMPLATE.format('main'))
        self.pin.third_party = lambda: {}
        self.pin.pin_image = lambda repo, tag: {'repo': repo, 'tag': tag, 'digest': 'sha256:x'}
        self.kv = d / 'kv'
        self.kv.mkdir()
        (d / 'bin').mkdir()
        (d / 'bin/wrangler').write_text(FAKE)
        (d / 'bin/wrangler').chmod(0o755)
        env = mock.patch.dict(os.environ, KV=str(self.kv), PATH=f'{d / "bin"}:{os.environ["PATH"]}')
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('WRANGLER', None)
        self.old = "VARIC_VERSION='1.0.0'\necho from the 1.0.0 commit\n"
        self.put('latest', '1.0.0')
        self.put('installer/1.0.0', self.old)
        self.put('release/1.0.0', json.dumps({'images': {}, 'commit': 'old'}))
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def put(self, key, value):
        (self.kv / key.replace('/', '%')).write_text(value)

    def get(self, key):
        return (self.kv / key.replace('/', '%')).read_text()

    def test_pin_stages_records_its_commit_and_renders_its_own_installer(self):
        self.pin.pin('1.1.0', 'abc123')
        self.assertEqual(self.get('latest'), '1.0.0')
        rec = json.loads(self.get('release/1.1.0'))
        self.assertEqual(rec['commit'], 'abc123')
        self.assertEqual(rec['images']['varic-web']['tag'], '1.1.0')
        self.assertEqual(self.get('installer/1.0.0'), self.old, 'an earlier version is untouched')
        self.assertIn("VARIC_VERSION='1.1.0'", self.get('installer/1.1.0').splitlines())
        self.assertIn('echo from main', self.get('installer/1.1.0'))

    def test_a_pinned_version_is_never_rewritten_unless_republished(self):
        with self.assertRaises(SystemExit) as e:
            self.pin.pin('1.0.0', 'new')
        self.assertIn('already pinned', str(e.exception))
        self.assertEqual(self.get('installer/1.0.0'), self.old)
        self.pin.pin('1.0.0', 'new', republish=True)
        self.assertEqual(json.loads(self.get('release/1.0.0'))['commit'], 'new')

    def test_promote_moves_latest_only_to_a_pinned_version(self):
        self.pin.pin('1.1.0', 'abc123')
        self.pin.promote('1.1.0')
        self.assertEqual(self.get('latest'), '1.1.0')
        with self.assertRaises(SystemExit) as e:
            self.pin.promote('9.9.9')
        self.assertIn('not pinned', str(e.exception))
        self.put('release/1.2.0', '{}')  # a record whose installer never landed
        with self.assertRaises(SystemExit):
            self.pin.promote('1.2.0')
        self.assertEqual(self.get('latest'), '1.1.0')

    def test_a_uat_build_pins_under_its_own_name(self):
        self.pin.pin('1.1.0-uat.3', 'abc123')
        self.assertEqual(
            json.loads(self.get('release/1.1.0-uat.3'))['images']['varic-web']['tag'], '1.1.0-uat.3'
        )
        self.assertIn("VARIC_VERSION='1.1.0-uat.3'", self.get('installer/1.1.0-uat.3').splitlines())
        for bad in ('1.1', '1.1.0-rc.1', '1.1.0-uat.x', 'latest'):
            with self.assertRaises(SystemExit):
                self.pin.pin(bad, 'abc123')

    def release_setup(self):
        self.pin.pin_image = lambda repo, tag: {
            'repo': repo,
            'tag': tag,
            'digest': f'sha256:{repo[-3:]}',
        }
        self.pin.pin('1.1.0-uat.3', 'abc123', suffix='-b')

    def test_release_records_a_build_as_its_version_on_varics_own_images(self):
        self.release_setup()
        self.assertEqual(
            json.loads(self.get('release/1.1.0-uat.3'))['images']['varic-web']['repo'],
            'ghcr.io/varic-org/varic-web-b',
        )
        self.pin.release('1.1.0', '1.1.0-uat.3', 'abc123')
        rec = json.loads(self.get('release/1.1.0'))
        self.assertEqual((rec['commit'], rec['build']), ('abc123', '1.1.0-uat.3'))
        built = json.loads(self.get('release/1.1.0-uat.3'))['images']
        for n in self.pin.VARIC:
            self.assertEqual(rec['images'][n]['repo'], f'ghcr.io/varic-org/{n}')
            self.assertEqual(rec['images'][n]['tag'], '1.1.0')
        self.assertEqual(set(rec['images']), set(built))
        self.assertIn("VARIC_VERSION='1.1.0'", self.get('installer/1.1.0').splitlines())
        self.assertEqual(self.get('latest'), '1.0.0', 'release does not move latest; promote does')

    def test_release_refuses_another_commit_another_version_or_an_unpinned_build(self):
        self.release_setup()
        for args, why in (
            (('1.1.0', '1.1.0-uat.3', 'other'), 'pinned from abc123'),
            (('1.2.0', '1.1.0-uat.3', 'abc123'), 'not a uat build of 1.2.0'),
            (('1.1.0', '1.1.0-uat.9', 'abc123'), 'not pinned'),
        ):
            with self.assertRaises(SystemExit) as e:
                self.pin.release(*args)
            self.assertIn(why, str(e.exception))
        self.assertFalse((self.kv / 'release%1.1.0').exists())

    def test_a_released_version_is_never_rewritten_unless_republished(self):
        self.release_setup()
        self.pin.release('1.1.0', '1.1.0-uat.3', 'abc123')
        with self.assertRaises(SystemExit) as e:
            self.pin.release('1.1.0', '1.1.0-uat.3', 'abc123')
        self.assertIn('already released', str(e.exception))
        self.pin.release('1.1.0', '1.1.0-uat.3', 'abc123', republish=True)

    def test_pin_takes_varics_images_from_a_suffixed_repository(self):
        self.pin.pin('1.1.0', 'abc123', suffix='-b')
        rec = json.loads(self.get('release/1.1.0'))
        self.assertEqual(rec['images']['varic-web']['repo'], 'ghcr.io/varic-org/varic-web-b')
        self.assertEqual(rec['images']['varic-web']['tag'], '1.1.0')

    def test_the_worker_serves_uat_builds_by_name(self):
        self.assertIn('(?:-uat\\.\\d+)?', WORKER)

    def test_seed_copies_the_live_record_once_as_served(self):
        live = {
            'https://get.test/releases.json': json.dumps(
                {'latest': '1.0.0', 'releases': {'1.0.0': {'web': 1}}, 'commits': {}}
            ),
            'https://get.test/v/1.0.0': self.old,
        }
        with self.assertRaises(SystemExit) as e:
            self.pin.seed_from_live('https://get.test/', fetch=live.__getitem__)
        self.assertIn('not empty', str(e.exception))
        for p in self.kv.iterdir():
            p.unlink()
        self.pin.seed_from_live('https://get.test/', fetch=live.__getitem__)
        self.assertEqual(self.get('installer/1.0.0'), self.old)
        self.assertEqual(
            json.loads(self.get('release/1.0.0')), {'images': {'web': 1}, 'commit': None}
        )
        self.assertEqual(self.get('latest'), '1.0.0')

    def test_seed_refuses_an_answer_for_another_version(self):
        for p in self.kv.iterdir():
            p.unlink()
        live = {
            'https://get.test/releases.json': json.dumps({'latest': '', 'releases': {'1.0.0': {}}}),
            'https://get.test/v/1.0.0': "VARIC_VERSION='0.9.0'\n",
        }
        with self.assertRaises(SystemExit) as e:
            self.pin.seed_from_live('https://get.test', fetch=live.__getitem__)
        self.assertIn('does not serve the 1.0.0 installer', str(e.exception))
        self.assertEqual(list(self.kv.iterdir()), [], 'nothing written before every check')

    def test_a_placeholder_namespace_fails_closed(self):
        (self.pin.HERE / 'wrangler.jsonc').write_text('"id": "REPLACE_WITH_X"')
        with self.assertRaises(SystemExit) as e:
            self.pin.promote('1.0.0')
        self.assertIn('no RELEASES KV namespace', str(e.exception))

    def test_release_yml_pin_line_parses_with_the_uat_suffix(self):
        # The workflow's own command line, through pin.py's real parser: a value starting
        # with "-" given as a separate word is read as an option and the step dies.
        wf = (ROOT / '.github/workflows/release.yml').read_text()
        line = next(ln for ln in wf.splitlines() if 'pin.py pin "$VERSION"' in ln)
        words = shlex.split(line.replace('"${again[@]}"', '').strip())
        argv = [w.replace('$VERSION', '1.0.15-uat.1').replace('$SHA', 'abc') for w in words]
        seen = mock.Mock()
        with mock.patch.object(self.pin, 'pin', seen), mock.patch('sys.argv', argv[1:]):
            self.pin.main()
        seen.assert_called_once_with('1.0.15-uat.1', 'abc', False, '-uat')

    def test_the_worker_serves_only_kv(self):
        self.assertNotIn('import ', WORKER)
        self.assertIn('env.RELEASES.get(`installer/${version}`)', WORKER)
        conf = (ROOT / 'infra/get-varic/wrangler.jsonc').read_text()
        self.assertIn('"binding": "RELEASES"', conf)
        for gone in ('releases.json', 'installers.json'):
            self.assertFalse((ROOT / 'infra/get-varic' / gone).exists(), gone)


if __name__ == '__main__':
    unittest.main()
