"""The model process never sees the app's own secrets.

Everything here is real -- the routes, `subscription_llm`, `ClaudeSession`, the Agent SDK's
own subprocess transport -- except the model: `claude` is a recorder that writes down the
NAMES in its environment (every start, the SDK's `claude -v` probe included) and then
becomes the scripted stub the desktop e2e uses.

The server's environment is seeded with what a desktop server holds (the app's host token,
the install secret every stored credential is encrypted under, its Django settings) and
what a developer's shell may hold (an API key, another login). Each of the three ways the
backend starts the CLI must hand it an exact allowlist: a name outside it is a failure,
whatever its value.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_subscription_llm_env
"""

import json
import os
import stat
import sys
from pathlib import Path
from unittest.mock import patch

from django.test import TransactionTestCase, override_settings, tag

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from .. import subscription_llm
from ..api import core_chat
from ..credresolve import write_secret
from ..factories import vendor_model
from ..models import Project
from .test_local_box import _Create
from .test_subscription_llm import frames

OAUTH = 'sk-ant-oat01-FAKE-subscription-llm-env-token'
MODEL = 'claude-sonnet-5-5'
STUB = Path(__file__).resolve().parents[4] / 'infra' / 'scripts' / 'e2e_desktop_claude_stub.py'

#: Everything the CLI may be started with. Nothing else, by name.
ALLOWED = {
    # the credential, and where the CLI keeps its state for this one turn
    'CLAUDE_CODE_OAUTH_TOKEN',
    'CLAUDE_CONFIG_DIR',
    'HOME',
    # Varic's own output ceiling (`auth.child_env`): the CLI alone asks for 128,000
    'CLAUDE_CODE_MAX_OUTPUT_TOKENS',
    # what any program needs to run and to reach the network
    'PATH',
    'TMPDIR',
    'LANG',
    'LC_ALL',
    'SSL_CERT_FILE',
    'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS',
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NO_PROXY',
    'ALL_PROXY',
    # set by the Agent SDK itself
    'CLAUDE_CODE_ENTRYPOINT',
    'CLAUDE_AGENT_SDK_VERSION',
    'PWD',
}
#: What the recorder's own interpreter adds to its environment as it starts (macOS; a C
#: locale). Not something its parent handed it.
INTERPRETER = {'__CF_USER_TEXT_ENCODING', 'LC_CTYPE'}

SERVER = {
    'VARIC_HOST_TOKEN': 'the-apps-own-host-token-0123456789abcdef',
    'VARIC_INSTALL_SECRET': 'the-install-secret-0123456789abcdef',
    'DJANGO_SETTINGS_MODULE': os.environ.get('DJANGO_SETTINGS_MODULE', 'config.settings'),
    'DJANGO_SECRET_KEY': 'a-django-secret',
    'ANTHROPIC_API_KEY': 'sk-ant-api03-AMBIENT',
    'ANTHROPIC_AUTH_TOKEN': 'ambient-auth',
    'OPENAI_API_KEY': 'sk-ambient-openai',
    'VARIC_DATA_DIR': '/somewhere/backend',
    'GITHUB_TOKEN': 'ghp_ambient',
}

RECORDER = """#!{python}
import json, os, sys
with open(os.path.join({out!r}, '%d.names.json' % os.getpid()), 'w') as fh:
    json.dump({{'argv': sys.argv[1:], 'names': sorted(os.environ),
               'valued': sorted(k for k, v in os.environ.items() if v)}}, fh)
os.environ['E2E_STUB_DIR'] = {out!r}
os.execv({python!r}, [{python!r}, {stub!r}, *sys.argv[1:]])
"""


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc', MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class TheCliIsStartedWithAnExactAllowlist(TransactionTestCase):
    create = _Create.create

    def setUp(self):
        _Create.setUp(self)
        res = self.create(repo_path=str(self.repo), model=vendor_model('anthropic'))
        self.project = Project.objects.get(pk=res.json()['id'])
        write_secret(self.project, ANTHROPIC, OAUTH, kind=ANTHROPIC_SUBSCRIPTION)
        self.out = Path(self.tmp, 'seen')
        self.out.mkdir()
        bin_dir = Path(self.tmp, 'bin')
        bin_dir.mkdir()
        cli = bin_dir / 'claude'
        cli.write_text(RECORDER.format(python=sys.executable, out=str(self.out), stub=str(STUB)))
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        path = f'{bin_dir}{os.pathsep}{os.environ.get("PATH", "")}'
        env = patch.dict(os.environ, {**SERVER, 'PATH': path})
        env.start()
        self.addCleanup(env.stop)

    def starts(self) -> list:
        return [json.loads(p.read_text()) for p in sorted(self.out.glob('*.names.json'))]

    def assert_exact(self, what: str):
        starts = self.starts()
        turns = [s for s in starts if '--input-format' in s['argv']]
        self.assertEqual(len(turns), 1, f'{what}: {[s["argv"][:2] for s in starts]}')
        for seen in starts:  # every start: the turn, and any probe that came before it
            names = set(seen['names']) - INTERPRETER
            self.assertEqual(names - ALLOWED, set(), f'{what} {seen["argv"][:1]}')
            for name in ('VARIC_HOST_TOKEN', 'VARIC_INSTALL_SECRET', 'ANTHROPIC_API_KEY'):
                self.assertNotIn(name, names, what)
            self.assertFalse([n for n in names if n.startswith('DJANGO_')], what)
        names = set(turns[0]['names']) - INTERPRETER
        handed = {n for n in ALLOWED if os.environ.get(n)}
        always = {'CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_CONFIG_DIR', 'HOME', 'PWD',
                  'CLAUDE_CODE_MAX_OUTPUT_TOKENS'}  # fmt: skip
        sdk = {'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_AGENT_SDK_VERSION'}
        self.assertEqual(names, handed | always | sdk, what)
        self.assertEqual(set(turns[0]['valued']) - INTERPRETER, names, what)  # none handed empty

    def test_a_chat_turn(self):
        res = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            {'message': 'what is in the README?', 'model': MODEL},
            content_type='application/json',
        )
        got = frames(res)
        self.assertEqual(got[-1].get('done'), True, got)
        self.assert_exact('run_rounds')

    def test_a_tool_free_completion(self):
        text, tokens_in, _out = subscription_llm.complete(self.project, MODEL, 'say something')
        self.assertEqual((text, tokens_in), ('STUB COMPLETION', 11))
        self.assert_exact('complete')

    def test_a_conversation_summary(self):
        self.assertEqual(core_chat._summarise(self.project, 'sys', 'p'), 'STUB COMPLETION')
        self.assert_exact('summaries')
