"""The default skills are created once per project, whoever asks and however many at once.

`ensure_default_skills` runs on every Skills-tab load and every default-workflow seed. It
was a `get_or_create` on a lookup no constraint backs, so two first requests at once each
created the row, and from then on every load raised `MultipleObjectsReturned` (a 500 on the
Skills tab, for good). Pinned:

  * two callers at once leave one row per default skill;
  * a project that already has the duplicates lists its skills (200) and gains no more;
  * a workflow step that names a duplicated skill gets the oldest row.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_default_skills_once
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_default_skills_once
"""

import threading
from collections import Counter

from django.contrib.auth.models import User
from django.db import connections
from django.test import TestCase, TransactionTestCase, tag

from devtools.factories import mkproject

from ..default_skills import DEFAULT_SKILLS, ensure_default_skills
from ..default_workflows import _skill_ids_by_name
from ..models import Skill, skills_for

NAMES = sorted(s['name'] for s in DEFAULT_SKILLS)


@tag('desktop')
class TwoCallersAtOnce(TransactionTestCase):
    def test_leave_one_row_per_default_skill(self):
        project = mkproject(name='P', owner=User.objects.create_user('me', 'me@example.com', 'pw'))
        start, errors = threading.Barrier(2), []

        def ask():
            try:
                start.wait(timeout=10)
                ensure_default_skills(project.workspace, project.owner)
            except Exception as exc:  # noqa: BLE001 -- reported by the assertion below
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=ask) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertEqual(errors, [])
        names = sorted(skills_for(project).values_list('name', flat=True))
        self.assertEqual(names, NAMES)


@tag('desktop')
class AProjectThatAlreadyHasDuplicates(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.project = mkproject(name='P', owner=self.user)
        ensure_default_skills(self.project.workspace, self.project.owner)
        self.twice = NAMES[0]
        self.oldest = skills_for(self.project).get(name=self.twice)
        Skill.objects.create(project=self.project, owner=self.user, name=self.twice, body='again')
        self.client.force_login(self.user)

    def test_its_skills_are_listed_and_no_more_are_made(self):
        res = self.client.get(f'/api/agent/workflow/skills/?project_id={self.project.id}')
        self.assertEqual(res.status_code, 200, res.content)
        counts = Counter(row['name'] for row in res.json())
        self.assertEqual(counts, Counter({**dict.fromkeys(NAMES, 1), self.twice: 2}))
        self.assertEqual(ensure_default_skills(self.project.workspace, self.project.owner), 0)

    def test_a_step_that_names_the_skill_gets_the_oldest_row(self):
        self.assertEqual(
            _skill_ids_by_name(self.project, {self.twice}), {self.twice: self.oldest.id}
        )
