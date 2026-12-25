"""Who may use a connection is decided in one place, `connection_scope.usable`. Reading
connections any other way -- `connection_scope.visible` / `visible_q` / `first`, the
`Connection` manager, or a reverse `agent_connections` -- skips that decision, so every module
that does is named here with why it may. The list only shrinks: a new reader fails, and so does
an entry that no longer reads.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_seam
"""

import ast
from pathlib import Path

from django.test import SimpleTestCase, tag

BACKEND = Path(__file__).resolve().parents[2]
UNSCOPED = {'visible', 'visible_q', 'first'}

#: module -> why it reads connections without asking who the reader is.
ALLOWED = {
    'devtools/chat_sources.py': 'the GitHub row, and the name of a ticked row its sender may not use',
    'devtools/agents_sources.py': 'ids a saved setting may keep; no secret read',
    'devtools/agents_slack.py': 'Slack rows, not restrictable',
    'devtools/agents_slack_apps.py': 'Slack rows, not restrictable',
    'devtools/agents_socket.py': 'Slack rows, not restrictable',
    'devtools/slack_own_app.py': 'Slack rows, not restrictable',
    'devtools/agents_teams.py': 'Teams rows, not restrictable',
    'devtools/teams_setup.py': 'Teams rows, not restrictable',
    'devtools/code_hosts/github.py': 'GitHub rows, not restrictable',
    'devtools/api/core_credentials.py': 'AI account and GitHub rungs',
    'devtools/api/projects.py': 'whether a project holds its own AI account',
    'devtools/management/commands/rotate_credential_key.py': 're-encrypts every row',
    'devtools/tasks/projects.py': 'deletes a purged project’s rows',
    'devtools/factories.py': 'test fixtures',
    'agentbuilder/api_workflow_connections.py': 'the Integrations page: list and manage',
    'agentbuilder/api_workflow_mcp_oauth.py': 'name uniqueness on the Integrations page',
    'agentbuilder/api_workflow_mcp_oauth_callback.py': 'a sign-in returning to its own row',
    'agentbuilder/api_workflow_slack.py': 'Slack rows, not restrictable',
    'agentbuilder/api_workflow_slack_oauth.py': 'Slack rows, not restrictable',
    'agentbuilder/slack_team.py': 'Slack rows, not restrictable',
    'agentbuilder/slack_ingest.py': 'Slack rows, not restrictable',
    'agentbuilder/helpers.py': 'the GitHub row, not restrictable',
    'agentbuilder/mcp_oauth/flow.py': 'locks the row a sign-in is writing',
    'agentbuilder/mcp_oauth/refresh.py': 'locks a row already read through the seam',
    'agentbuilder/cloud_degradation_harness.py': 'test fixtures',
    'agentbuilder/pr_comments_harness.py': 'test fixtures',
}


def _skipped(path: Path) -> bool:
    parts = path.relative_to(BACKEND).parts
    return 'tests' in parts or 'migrations' in parts or path.name.startswith('test')


def _reads_unscoped(tree) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if (node.module or '').split('.')[-1] == 'connection_scope':
                if UNSCOPED & {a.name for a in node.names}:
                    return True
        elif isinstance(node, ast.Attribute):
            base = node.value
            name = base.id if isinstance(base, ast.Name) else getattr(base, 'attr', '')
            if name == 'connection_scope' and node.attr in UNSCOPED:
                return True
            if name == 'Connection' and node.attr == 'objects':
                return True
            if node.attr == 'agent_connections':
                return True
    return False


def readers() -> set[str]:
    found = set()
    for path in sorted(BACKEND.rglob('*.py')):
        if _skipped(path):
            continue
        if _reads_unscoped(ast.parse(path.read_text(encoding='utf-8'))):
            found.add(path.relative_to(BACKEND).as_posix())
    return found


@tag('desktop')
class OnlyNamedModulesReadConnectionsUnscoped(SimpleTestCase):
    def test_the_scan_sees_the_backend(self):
        self.assertIn('agentbuilder/api_workflow_connections.py', readers())

    def test_no_new_module_reads_connections_past_the_seam(self):
        new = readers() - set(ALLOWED)
        self.assertEqual(
            new, set(), 'read through connection_scope.usable, or name the module and why here'
        )

    def test_an_entry_that_no_longer_reads_is_removed(self):
        self.assertEqual(set(ALLOWED) - readers(), set(), 'drop these from ALLOWED')

    def test_each_kind_of_unscoped_read_is_caught(self):
        for source in (
            'from devtools.connection_scope import visible',
            'from .connection_scope import first, usable',
            'rows = connection_scope.visible_q(project)',
            'rows = Connection.objects.filter(pk=1)',
            'rows = models.Connection.objects.all()',
            'rows = workspace.agent_connections.all()',
        ):
            self.assertTrue(_reads_unscoped(ast.parse(source)), source)
        for source in (
            'from devtools.connection_scope import usable, may_use, SYSTEM',
            'rows = connection_scope.usable(actor, project)',
            'rows = agents.visible(user)',
        ):
            self.assertFalse(_reads_unscoped(ast.parse(source)), source)
