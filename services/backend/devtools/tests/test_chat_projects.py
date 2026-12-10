"""Other projects as a chat's sources (`chat_projects`): the picker's list, every project on
by default, the send's refusal of a project the person cannot read, and a ticked project's
code read through its own checkout — never GitHub.

Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_projects
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase

from llm_core.providers.vendor_tools import RoundResult

from ..factories import attach_box, mkproject
from .test_chat_vendor_rounds import _Base, _final_result


class FakeReader:
    """A project's checkout: answers with its own project's name, so a routed call proves
    which checkout it reached."""

    offline = False
    box_name = 'box'

    def __init__(self, project):
        self.name = project.name
        self.prefetched = []

    def read(self, path):
        return f'{self.name}:{path}: MMI_ENABLED = True'

    def grep(self, pattern, extension=None, path=None):
        return f'{self.name}/settings.py:3: {pattern}'

    def prefetch(self, calls):
        self.prefetched.append(calls)

    def tree(self):
        return f'{self.name}/'

    def architecture(self):
        return ''

    def _head(self):
        return {'sha': 'a1b2c3d4e5'}, ''


def _read(project=None, path='settings.py'):
    args = {'path': path, **({'project': project} if project else {})}
    return RoundResult(
        '', [{'id': 't0', 'name': 'read_file', 'input': args}], 'tool_use', 'm', 1, 1
    )


class _Projects(_Base):
    def setUp(self):
        super().setUp()
        self._add_openai_key()
        self.other = mkproject(name='backend', owner=self.user, github_repo='o/backend')
        attach_box(self.other)
        self.no_code = mkproject(name='no-box', owner=self.user, github_repo='o/nobox')
        stranger = User.objects.create_user('stranger', 's@t.com', 'pw')
        self.foreign = mkproject(name='theirs', owner=stranger, github_repo='x/theirs')
        attach_box(self.foreign)
        readers = {}
        self.readers = readers

        def reader_for(project):
            return readers.setdefault(project.id, FakeReader(project))

        for target, side in (
            ('devtools.box_code.reader_for', reader_for),
            ('devtools.box_code.online', lambda box: box is not None),
        ):
            patcher = patch(target, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _turn(self, rounds, sources):
        with patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_:
            resp = self._post({'message': 'which flag enables MMI?', 'sources': sources})
        return resp, round_


class ThePickersList(_Projects):
    def test_lists_the_workspaces_other_projects_that_have_code(self):
        resp = self.client.get(f'/api/devtools/chat/projects/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {
                'projects': [
                    {
                        'id': f'project-{self.other.id}',
                        'name': 'backend',
                        'repo': 'o/backend',
                        'mode': 'cloud',
                        'online': True,
                    }
                ],
                'unreached': '',
            },
        )

    def test_the_workspace_chat_lists_every_readable_project(self):
        attach_box(self.project)
        ws = self.project.workspace_id
        resp = self.client.get(f'/api/devtools/workspaces/{ws}/chat/projects/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual({r['name'] for r in resp.json()['projects']}, {'P', 'backend'})


class TheSend(_Projects):
    def test_a_send_that_names_nothing_reads_every_project_online(self):
        rounds = [_read(project='backend'), _final_result('MMI_ENABLED.')]
        resp, round_ = self._turn(rounds, None)
        self.assertEqual(resp.status_code, 200)
        tools = {t['name']: t for t in round_.call_args_list[0].args[4]}
        self.assertEqual(
            tools['read_file']['input_schema']['properties']['project']['enum'], ['backend']
        )
        self.assertIn('backend @ a1b2c3d', self._frames(resp)[-1]['sources']['used'])

    def test_a_project_the_person_cannot_read_is_refused_by_id(self):
        for project in (self.foreign, self.no_code):
            resp, _ = self._turn([_final_result()], [f'project-{project.id}'])
            self.assertEqual(resp.status_code, 400)
            self.assertIn(f'project-{project.id}', resp.json()['detail'])

    def test_a_ticked_project_is_read_through_its_own_checkout(self):
        rounds = [_read(project='backend'), _final_result('MMI_ENABLED.')]
        resp, round_ = self._turn(rounds, [f'project-{self.other.id}'])
        self.assertEqual(resp.status_code, 200)
        # The tools name it, the prompt says search it first, the call reached ITS checkout.
        first = round_.call_args_list[0]
        tools = {t['name']: t for t in first.args[4]}
        self.assertEqual(
            tools['read_file']['input_schema']['properties']['project']['enum'], ['backend']
        )
        self.assertIn('backend — o/backend (at a1b2c3d)', first.kwargs['system'])
        results = round_.call_args_list[1].args[3][-1]['content']
        self.assertIn('backend:settings.py: MMI_ENABLED = True', str(results))
        done = self._frames(resp)[-1]
        self.assertEqual(done['sources']['projects'], [{'name': 'backend', 'commit': 'a1b2c3d'}])
        self.assertIn('backend @ a1b2c3d', done['sources']['used'])

    def test_with_every_project_unticked_the_tools_are_what_they_were(self):
        rounds = [_read(), _final_result()]
        resp, round_ = self._turn(rounds, [])
        self.assertEqual(resp.status_code, 200)
        tools = {t['name']: t for t in round_.call_args_list[0].args[4]}
        self.assertNotIn('project', tools['read_file']['input_schema']['properties'])
        self.assertNotIn('OTHER PROJECTS', round_.call_args_list[0].kwargs['system'])

    def test_an_unticked_project_named_in_a_call_is_refused_to_the_model(self):
        rounds = [_read(project='backend'), _final_result()]
        resp, round_ = self._turn(rounds, [])
        self.assertEqual(resp.status_code, 200)
        results = str(round_.call_args_list[1].args[3][-1]['content'])
        self.assertIn('is not a project ticked for this chat', results)


class TheWorkspaceChatsTools(SimpleTestCase):
    def test_a_ticked_project_names_every_tool_once(self):
        """Claude refuses a turn that names a tool twice ("Tool names must be unique"): the
        workspace chat with a project ticked once offered the database and file tools twice."""
        from integrations.database import chat_tool as chat_db
        from llm_core import outputs as chat_out

        from .. import api, chat_projects

        tools = chat_projects.turn_code_tools(
            None, ['backend', 'scratch'], api.CHAT_TOOL_DEFINITIONS, [chat_db.SPEC, chat_out.SPEC]
        )
        names = [t['name'] for t in tools]
        self.assertEqual(len(names), len(set(names)), names)
        self.assertIn(chat_db.SPEC['name'], names)
        self.assertIn(chat_out.SPEC['name'], names)
