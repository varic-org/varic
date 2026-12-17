"""A ticket stage runs on the CLI its model needs, holding its own vendor's credential and no
other one, for all five AIs a project can choose (ANY_MODEL_PLAN slices 8, 10): Claude on
claude, ChatGPT on codex, Gemini on pi at Google, the user's own server on pi over the wire
its connect found.

The control plane hands the runner EVERY credential this project holds (a mixed crew needs
them), so the jail is the line: each child's environment and every file written into its jail
must carry its own vendor's secret and none of the others. A stage with no credential of its
own is refused by name, whatever keys sit in the runner's environment.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_vendor_matrix_runtime -v
"""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402
import runtime as runtime_seam  # noqa: E402

from runner.runtime.dispatch_harness import _Spy  # noqa: E402

SECRET = {
    'anthropic': 'sk-ant-api03-own-anthropic',
    'openai': 'sk-own-openai',
    'google': 'own-gemini',
    'endpoint': 'zz-own-server-key',
}
SERVER = {
    'base_url': 'https://gpu-01.acme.example/v1',
    'token': SECRET['endpoint'],
    'wire': 'chat-completions',
    'windows': {'qwen3:8b': 16384},
}
#: (vendor, model, the runtime it must run on, the wire on a server)
MATRIX = (
    ('anthropic', 'claude-sonnet-5-5', 'claude', ''),
    ('openai', 'gpt-6.1-terra', 'codex', ''),
    ('google', 'gemini-4-hydrogen', 'pi', ''),
    ('endpoint', 'endpoint/qwen3:8b', 'endpoint', 'chat-completions'),
    ('endpoint', 'endpoint/qwen3:8b', 'endpoint', 'messages'),
)
PI_API = {'chat-completions': 'openai-completions', 'messages': 'anthropic-messages'}
#: Keys sitting in the RUNNER's own environment: never a stand-in for a project's.
AMBIENT = {
    'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT',
    'OPENAI_API_KEY': 'sk-AMBIENT-openai',
    'GEMINI_API_KEY': 'AMBIENT-gemini',
}


def _every_credential(wire='chat-completions'):
    return {
        'provider_keys': {p: SECRET[p] for p in ('anthropic', 'openai', 'google')},
        'anthropic_key': SECRET['anthropic'],
        'endpoint': {**SERVER, 'wire': wire},
    }


def _jail_text(env) -> str:
    """Every file a runtime's jail holds, as one string: where a key could have been written."""
    roots = {v for k, v in env.items() if k in ('CODEX_HOME', 'PI_CODING_AGENT_DIR')}
    out = []
    for root in roots:
        for dirpath, _, files in os.walk(root):
            for name in files:
                with open(os.path.join(dirpath, name), encoding='utf-8', errors='replace') as f:
                    out.append(f.read())
    return '\n'.join(out)


class _Matrix(unittest.TestCase):
    def setUp(self):
        self._saved = dict(runtime_seam._REGISTRY)
        self.addCleanup(runtime_seam._REGISTRY.update, self._saved)
        self.seen = {}
        for rid in ('claude', 'codex', 'pi', 'endpoint'):
            spy = _Spy(rid, self._saved[rid])

            def capture(_rid=rid, **kw):
                env = kw.get('env') or {}
                self.seen[_rid] = {'env': dict(env), 'jail': _jail_text(env), 'kw': kw}
                return 'ok'

            spy.run = capture
            runtime_seam._REGISTRY[rid] = spy
        env = mock.patch.dict(os.environ, AMBIENT)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
        # What the runner does first when it starts (`main.cli`, R577).
        main._creds.drop_operator_keys(os.environ, main._VENDOR_AGENT_ENV)

    def run_stage(self, model, creds, **kw):
        # A claude stage takes its key the way the agent loop hands it: in the child's env.
        extra = {'ANTHROPIC_API_KEY': creds['anthropic_key']} if creds.get('anthropic_key') else {}
        return main.run_model(prompt='p', model=model, creds=creds, extra_env=extra, **kw)


class EachStageRunsOnItsOwnCLI(_Matrix):
    def test_the_model_picks_the_runtime(self):
        for vendor, model, rid, _ in MATRIX:
            with self.subTest(vendor=vendor, model=model):
                self.assertEqual(main.runtime_for(model).profile.id, rid)

    def test_each_stage_holds_its_own_vendors_secret_and_no_other(self):
        for vendor, model, rid, wire in MATRIX:
            for full_tools in (False, True):
                with self.subTest(vendor=vendor, wire=wire, full_tools=full_tools):
                    self.seen.clear()
                    self.run_stage(model, _every_credential(wire or 'chat-completions'),
                                   full_tools=full_tools)  # fmt: skip
                    self.assertEqual(list(self.seen), [rid])
                    held = json.dumps(self.seen[rid]['env']) + self.seen[rid]['jail']
                    self.assertIn(SECRET[vendor], held)
                    for other, secret in SECRET.items():
                        if other != vendor:
                            self.assertNotIn(secret, held, f'{other} key reached {rid}')
                    for secret in AMBIENT.values():
                        self.assertNotIn(secret, json.dumps(self.seen[rid]['env']), rid)

    def test_a_server_stage_is_pointed_at_the_wire_its_connect_found(self):
        for vendor, model, rid, wire in MATRIX:
            if vendor != 'endpoint':
                continue
            with self.subTest(wire=wire):
                self.seen.clear()
                self.run_stage(model, _every_credential(wire))
                models = json.loads(self.seen[rid]['jail'])
                provider = models['providers']['endpoint']
                self.assertEqual(provider['api'], PI_API[wire])
                self.assertEqual(provider['baseUrl'], SERVER['base_url'])

    def test_a_gemini_stage_dials_google_on_its_own_api(self):
        self.run_stage('gemini-4-hydrogen', _every_credential())
        provider = json.loads(self.seen['pi']['jail'])['providers']['endpoint']
        self.assertEqual(provider['api'], 'google-generative-ai')
        self.assertEqual(provider['baseUrl'], 'https://generativelanguage.googleapis.com/v1beta')
        self.assertEqual(
            provider['models'], [{'id': 'gemini-4-hydrogen', 'input': ['text', 'image']}]
        )
        self.assertEqual(self.seen['pi']['env']['VARIC_ENDPOINT_KEY'], SECRET['google'])


class NoCredentialOfItsOwnIsARefusal(_Matrix):
    def test_the_runner_starts_with_no_vendor_key_of_its_own(self):
        for name in AMBIENT:
            self.assertNotIn(name, os.environ)

    def test_every_vendor_refuses_with_only_other_vendors_credentials_and_the_runners_env(self):
        for vendor, model, rid, wire in MATRIX:
            with self.subTest(vendor=vendor, wire=wire):
                self.seen.clear()
                creds = _every_credential(wire or 'chat-completions')
                if vendor == 'endpoint':
                    creds.pop('endpoint')
                elif vendor == 'anthropic':
                    creds.pop('anthropic_key')
                    creds['provider_keys'].pop('anthropic')
                else:
                    creds['provider_keys'].pop(vendor)
                with self.assertRaises(main.NoProjectCredential):
                    self.run_stage(model, creds)
                self.assertEqual(self.seen, {})


if __name__ == '__main__':
    unittest.main()
