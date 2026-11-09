"""KB v1, the /knowledge/ API and the 30-entry cap (docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.4).

The other half of the caps story. Entry #31 is REFUSED with guidance and never silently
dropped; retiring frees a slot; RESTORING a retired entry re-checks the cap, or retire → add
→ restore walks straight past the ceiling. Plus the CRUD surface the Knowledge tab drives
(create/list/update/delete/reorder), the 404 that keeps a stranger out of another user's
project, and `limits/` — which must serve the ENFORCING constants and the real block length
rather than the SPA's own literals, or the meter starts lying the day a constant moves.

The render-side cap is test_knowledge_render.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..knowledge import (
    KB_HEADING,
    KB_MAX_ENTRIES,
    KB_MAX_INJECT_CHARS,
    project_knowledge_block,
)
from ..models import ProjectKnowledge


# ───────────────────────────── CRUD + the cap ────────────────────────────────
class KnowledgeCrudTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user)
        self.client = Client()
        self.client.force_login(self.user)
        self.base = f'/api/devtools/projects/{self.project.id}/knowledge/'

    def _create(self, text):
        return self.client.post(
            self.base, data=_json.dumps({'text': text}), content_type='application/json'
        )

    def test_create_defaults_to_blessed_maintainer_and_appends_at_the_end(self):
        self._create('first')
        resp = self._create('second')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 'blessed')  # v1: hand-typed ⇒ blessed
        self.assertEqual(body['position'], 1)

    def test_the_thirty_first_entry_is_refused_with_guidance(self):
        for i in range(KB_MAX_ENTRIES):
            self.assertEqual(self._create(f'intent {i}').status_code, 200)
        resp = self._create('one too many')
        self.assertEqual(resp.status_code, 400)
        detail = resp.json()['detail']
        self.assertIn(str(KB_MAX_ENTRIES), detail)
        self.assertIn('Retire an entry', detail)
        # Refused, not silently dropped.
        self.assertEqual(
            ProjectKnowledge.objects.filter(project=self.project).count(), KB_MAX_ENTRIES
        )

    def test_retiring_frees_a_slot(self):
        for i in range(KB_MAX_ENTRIES):
            self._create(f'intent {i}')
        victim = ProjectKnowledge.objects.filter(project=self.project).first()
        self.client.patch(
            f'{self.base}{victim.id}/',
            data=_json.dumps({'status': 'retired'}),
            content_type='application/json',
        )
        self.assertEqual(self._create('now there is room').status_code, 200)

    def test_restoring_a_retired_entry_re_checks_the_cap(self):
        # Otherwise retire → add → restore walks straight past the ceiling.
        for i in range(KB_MAX_ENTRIES):
            self._create(f'intent {i}')
        victim = ProjectKnowledge.objects.filter(project=self.project).first()
        self.client.patch(
            f'{self.base}{victim.id}/',
            data=_json.dumps({'status': 'retired'}),
            content_type='application/json',
        )
        self._create('replacement')
        resp = self.client.patch(
            f'{self.base}{victim.id}/',
            data=_json.dumps({'status': 'blessed'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_empty_and_oversized_text_are_refused(self):
        self.assertEqual(self._create('   ').status_code, 400)
        self.assertEqual(self._create('z' * 301).status_code, 400)

    def test_list_hides_retired_unless_asked(self):
        self._create('live one')
        gone = ProjectKnowledge.objects.get(text='live one')
        self._create('another')
        self.client.patch(
            f'{self.base}{gone.id}/',
            data=_json.dumps({'status': 'retired'}),
            content_type='application/json',
        )
        self.assertEqual([r['text'] for r in self.client.get(self.base).json()], ['another'])
        self.assertEqual(len(self.client.get(self.base + '?include_retired=true').json()), 2)

    def test_update_text_and_delete(self):
        row_id = self._create('typo').json()['id']
        resp = self.client.patch(
            f'{self.base}{row_id}/',
            data=_json.dumps({'text': 'fixed'}),
            content_type='application/json',
        )
        self.assertEqual(resp.json()['text'], 'fixed')
        self.assertEqual(self.client.delete(f'{self.base}{row_id}/').status_code, 200)
        self.assertEqual(ProjectKnowledge.objects.filter(id=row_id).count(), 0)

    def test_reorder_renumbers_to_the_given_order(self):
        a = self._create('a').json()['id']
        b = self._create('b').json()['id']
        c = self._create('c').json()['id']
        resp = self.client.post(
            f'{self.base}reorder/',
            data=_json.dumps({'ids': [c, a, b]}),
            content_type='application/json',
        )
        self.assertEqual([r['id'] for r in resp.json()], [c, a, b])
        block, _ = project_knowledge_block(self.project)
        self.assertEqual(block, f'{KB_HEADING}\n- c\n- a\n- b')

    def test_limits_are_served_from_the_enforcing_constants(self):
        # The SPA meter must read the caps rather than mirror them as its own literals,
        # or it starts lying silently the day a constant moves.
        self._create('a')
        self._create('b')
        body = self.client.get(self.base + 'limits/').json()
        self.assertEqual(body['max_entries'], KB_MAX_ENTRIES)
        self.assertEqual(body['max_inject_chars'], KB_MAX_INJECT_CHARS)
        self.assertEqual(body['used_entries'], 2)
        # used_chars is the REAL block length, not an estimate.
        self.assertEqual(body['used_chars'], len(project_knowledge_block(self.project)[0]))

    def test_another_users_project_is_a_404(self):
        stranger = User.objects.create_user('s', 's@t.com', 'pw')
        client = Client()
        client.force_login(stranger)
        self.assertEqual(client.get(self.base).status_code, 404)
        self.assertEqual(
            client.post(
                self.base, data=_json.dumps({'text': 'mine now'}), content_type='application/json'
            ).status_code,
            404,
        )
