"""Auto / Manual on a box (R439 §1): set through the capture path both planes serve, kept on the
project across runs, served by `/setup/status/`, sent with the unit the box claims, and handed to
a live unit on its next beat so its conversation follows it from the next step.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_box_autonomy
"""

from ..models import ProjectSetupRecipe
from .test_setup_box_talk import BoxTalkCase


class TestAutonomyOnABox(BoxTalkCase):
    def test_manual_until_chosen_then_remembered_and_served(self):
        self.assertEqual(self.status()['autonomy'], 'manual')
        res = self.press({'autonomy': 'auto'})
        self.assertEqual((res.status_code, res.json()), (202, {'autonomy': 'auto'}))
        self.assertEqual(self.status()['autonomy'], 'auto')

    def test_an_unknown_value_is_refused(self):
        self.assertEqual(self.press({'autonomy': 'yolo'}).status_code, 400)

    def test_the_unit_a_box_claims_carries_it(self):
        self.press({'autonomy': 'auto'})
        self.press()
        self.assertEqual(self.claim()['autonomy'], 'auto')

    def test_a_flip_mid_run_rides_the_boxs_next_beat(self):
        self.press()
        unit = self.claim()
        self.press({'autonomy': 'auto'})
        inbox = self.beat(unit['work_id'])['inbox']
        self.assertEqual(inbox, [{'id': 1, 'kind': 'autonomy', 'value': 'auto'}])

    def test_it_outlives_a_run(self):
        self.press({'autonomy': 'auto'})
        self.press()
        unit = self.claim()
        self._box('post', f'/work/{unit["work_id"]}/result/', {'ok': False, 'error': 'x'})
        row = ProjectSetupRecipe.objects.get(project=self.project)
        self.assertEqual(row.run_detail.get('autonomy'), 'auto')
        self.assertEqual(self.status()['autonomy'], 'auto')
