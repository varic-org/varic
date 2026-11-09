"""Default review skills materialize lazily on the skills list (R89): a project
whose skills were never seeded gets the four defaults on first list, existing
rows — edited or not — are never overwritten by the lazy path, and the seed
command's --refresh updates only UNEDITED bodies.
"""

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from ..default_skills import DEFAULT_SKILLS, ensure_default_skills
from ..default_skills_legacy import POSTMORTEM_LEGACY_BODIES, POSTMORTEM_LEGACY_RETURNS
from ..fixtures import project_for
from ..models import Skill, skills_for

BASE = '/api/agent/workflow'


class DefaultSkillsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        self.client = Client()
        self.client.force_login(self.user)

    def _list(self):
        resp = self.client.get(f'{BASE}/skills/', {'project_id': self.project.id})
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_fresh_project_lists_the_four_defaults(self):
        names = {s['name'] for s in self._list()}
        self.assertEqual(names, {s['name'] for s in DEFAULT_SKILLS})

    def test_lazy_ensure_is_idempotent(self):
        self._list()
        self._list()
        self.assertEqual(skills_for(self.project).count(), len(DEFAULT_SKILLS))

    def test_lazy_path_never_overwrites_a_user_edit(self):
        self._list()
        s = skills_for(self.project).get(name='PR Review')
        s.body = 'my own rubric'
        s.save(update_fields=['body'])
        self._list()
        s.refresh_from_db()
        self.assertEqual(s.body, 'my own rubric')

    def test_user_created_skills_survive_alongside_defaults(self):
        Skill.objects.create(owner=self.user, project=self.project, name='House Rules', body='ours')
        names = {s['name'] for s in self._list()}
        self.assertIn('House Rules', names)
        self.assertEqual(len(names), len(DEFAULT_SKILLS) + 1)

    def test_refresh_carries_a_project_from_the_v1_DEBUG_CONTRACT_to_the_new_one(self):
        """The upgrade path for every project that already exists — which is the only
        reason a prompt fix ships at all. `headline` is a new FIELD as well as new prose,
        and BOTH halves had to be handled: the old shape made `is_unedited` say "edited"
        (locking every row out), and the refresh only ever wrote body + description (so an
        upgraded row would promise a field it did not declare)."""
        ensure_default_skills(self.project.workspace, self.project.owner)
        spec = next(s for s in DEFAULT_SKILLS if s['name'] == 'Postmortem')
        skills_for(self.project).filter(name='Postmortem').update(
            body=POSTMORTEM_LEGACY_BODIES['Postmortem'][0],
            returns=POSTMORTEM_LEGACY_RETURNS['Postmortem'][0],
        )

        call_command('seed_skills', '--refresh', project_id=self.project.id)

        got = skills_for(self.project).get(name='Postmortem')
        self.assertEqual(got.body, spec['body'], 'the v2 prose never arrived')
        self.assertEqual(list(got.returns), list(spec['returns']))
        self.assertIn('headline:text', got.returns)
        self.assertIn('## Write it to be read in a thread', got.body)

    def test_a_shape_the_user_CHANGED_is_never_refreshed(self):
        """The shape is the half that decides what the step IS, so a row whose prose is
        untouched but whose fields are the user's own stays the user's own."""
        ensure_default_skills(self.project.workspace, self.project.owner)
        skills_for(self.project).filter(name='Postmortem').update(
            body=POSTMORTEM_LEGACY_BODIES['Postmortem'][0], returns=['verdict:text']
        )
        call_command('seed_skills', '--refresh', project_id=self.project.id)
        got = skills_for(self.project).get(name='Postmortem')
        self.assertEqual(list(got.returns), ['verdict:text'])
        self.assertEqual(got.body, POSTMORTEM_LEGACY_BODIES['Postmortem'][0])

    def test_refresh_updates_unedited_but_not_edited(self):
        ensure_default_skills(self.project.workspace, self.project.owner)
        pr = skills_for(self.project).get(name='PR Review')
        pr.body = 'customized'
        pr.save(update_fields=['body'])
        sec = skills_for(self.project).get(name='Security Review')
        Skill.objects.filter(id=sec.id).update(body='# Security Review\n\nstale shipped-ish body')
        call_command('seed_skills', '--refresh', project_id=self.project.id)
        pr.refresh_from_db()
        self.assertEqual(pr.body, 'customized')  # edited: never clobbered
        # the stale body doesn't match any shipped version either -> also kept
        sec.refresh_from_db()
        self.assertEqual(sec.body, '# Security Review\n\nstale shipped-ish body')
