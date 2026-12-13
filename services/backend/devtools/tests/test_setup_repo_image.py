"""Setup in the repository's own image is asked once per project: the answer to the box's card
is kept on the project, sent with every later unit, and can be reset through `/setup/`.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_setup_repo_image
"""

from ..models import ProjectSetupRecipe
from .test_setup_box_talk import BoxTalkCase


def _card(pid):
    return {
        'event': 'needs_you',
        'ask': {
            'id': 'ask-img',
            'kind': 'permission',
            'question': "Set up inside this repository's own image?",
            'options': ['yes', 'no'],
            'name': 'docker build -f Dockerfile .',
            'key': f'repo-image:{pid}',
            'origin': 'varic',
        },
    }


class TestRepoImageConsent(BoxTalkCase):
    def answer(self, value):
        self.press()
        unit = self.claim()
        self.assertEqual(unit['repo_image'], '')
        self.beat(unit['work_id'], _card(self.project.pk))
        res = self.press({'answer': {'id': 'ask-img', 'value': value}})
        self.assertEqual(res.status_code, 202)
        return unit

    def kept(self):
        row = ProjectSetupRecipe.objects.get(project=self.project)
        return (row.run_detail or {}).get('repo_image')

    def test_a_yes_is_kept_and_the_next_unit_carries_it(self):
        unit = self.answer('yes')
        self.assertEqual(self.kept(), 'yes')
        self._box('post', f'/work/{unit["work_id"]}/result/', {'ok': False, 'error': 'x'})
        self.assertEqual(self.kept(), 'yes', 'the next claim wiped it')
        self.press()
        self.assertEqual(self.claim()['repo_image'], 'yes')

    def test_a_no_is_kept_too(self):
        self.answer('no')
        self.assertEqual(self.kept(), 'no')

    def test_another_cards_answer_keeps_nothing(self):
        self.press()
        unit = self.claim()
        card = _card(self.project.pk)
        card['ask']['key'] = 'npm install'
        self.beat(unit['work_id'], card)
        self.press({'answer': {'id': 'ask-img', 'value': 'yes'}})
        self.assertIsNone(self.kept())

    def test_it_is_reset_or_set_through_setup_and_nothing_else_is_taken(self):
        self.answer('yes')
        res = self.press({'repo_image': ''})
        self.assertEqual((res.status_code, res.json()), (202, {'repo_image': ''}))
        self.assertEqual(self.kept(), '')
        self.assertEqual(self.press({'repo_image': 'no'}).json(), {'repo_image': 'no'})
        self.assertEqual(self.press({'repo_image': 'maybe'}).status_code, 400)
