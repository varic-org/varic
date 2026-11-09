"""A setup that finishes after its project was deleted writes nothing for it (R402).

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_deleted
"""

from .. import setup_store
from ..models import Project, ProjectSetupRecipe
from .test_setup_box_interactive import _END, BoxSetupTestCase, _done_frame

_RESULT = {
    'ok': True,
    'runbook': '# Run it\n\n1. `npm ci`\n',
    'plan': {'commands': [{'argv': ['npm', 'ci'], 'exit_code': 0}], 'end_check': _END},
    'verified': True,
}


class DeletedMidRunTest(BoxSetupTestCase):
    def _delete(self):
        self.assertEqual(
            self.page.delete(f'/api/devtools/projects/{self.project.id}/').status_code, 204
        )

    def _recorded(self):
        row = ProjectSetupRecipe.objects.filter(project_id=self.project.id).first()
        return row is not None and (row.verified_status == 'ok' or bool(row.runbook))

    def test_a_verified_result_after_the_delete_is_not_recorded(self):
        self.press()
        unit = self.claim()
        self._delete()
        self.assertTrue(self.say(unit['work_id'])['cancel'])
        self.end(unit['work_id'], {**_RESULT, 'frame': _done_frame()})
        self.assertFalse(self._recorded())
        self.assertIsNotNone(Project.objects.get(pk=self.project.id).deleted_at)

    def test_a_checkpoint_after_the_delete_is_not_recorded(self):
        self.press()
        unit = self.claim()
        self._delete()
        self.seq += 1
        self._box(
            'post',
            f'/work/{unit["work_id"]}/progress/',
            {'seq': self.seq, 'frames': [], 'phase': 'thinking', 'checkpoint': _RESULT},
        )
        self.assertFalse(self._recorded())

    def test_the_writer_itself_refuses_a_deleted_project(self):
        self.press()
        self._delete()
        with self.assertRaises(setup_store.SetupRefused):
            setup_store.record(self.project, runbook='x', plan=_RESULT['plan'], verified=True)
        self.assertFalse(self._recorded())

    def test_a_live_project_still_records(self):
        self.press()
        unit = self.claim()
        self.end(unit['work_id'], {**_RESULT, 'frame': _done_frame()})
        self.assertTrue(self._recorded())
