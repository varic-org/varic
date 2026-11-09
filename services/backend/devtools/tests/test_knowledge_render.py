"""KB v1, the renderer and the blessed-only query (docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.4).

The story of this family is the caps, and this is where the render-side one is pinned. An
over-budget render truncates at an ENTRY boundary and says so visibly IN THE PROMPT, with
the marker deliberately appended OUTSIDE the budget — a marker that can itself be truncated
away is the silent failure the cap exists to prevent. An empty KB renders nothing at all,
not a lonely heading, which would assert "this project has no product intent" rather than
"nobody wrote any down". And once one entry does not fit, everything after it is dropped
too, so the injected list can never silently reorder itself by length.

`BlessedOnlyTest` is the ORM half of the same claim: only blessed entries are ever injected,
in position order, and never another project's. The entry cap is test_knowledge_crud; the
three injection surfaces are test_knowledge_prompt and test_knowledge_claim.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..harness.knowledge import _entry, _rows
from ..knowledge import (
    KB_HEADING,
    KB_MAX_INJECT_CHARS,
    project_knowledge_block,
    render_knowledge,
    render_knowledge_block,
)
from ..models import Project, ProjectKnowledge


# ───────────────────────── renderer (pure, no DB) ────────────────────────────
class RenderKnowledgeTest(TestCase):
    def test_shape_is_heading_then_one_bullet_per_entry(self):
        block, ids = render_knowledge_block(
            _rows('Users are retail investors.', 'Never charge for the free tier.')
        )
        self.assertEqual(
            block,
            f'{KB_HEADING}\n- Users are retail investors.\n- Never charge for the free tier.',
        )
        self.assertEqual(ids, [1, 2])

    def test_empty_kb_renders_nothing_at_all(self):
        # Not a heading with nothing under it: an empty section reads as a positive claim
        # that the project has no product intent.
        self.assertEqual(render_knowledge([]), '')
        self.assertEqual(render_knowledge_block([]), ('', []))

    def test_whitespace_only_entries_do_not_produce_an_empty_bullet(self):
        self.assertEqual(render_knowledge(_rows('   ', '')), '')

    def test_order_is_the_caller_order(self):
        block = render_knowledge(_rows('second', 'first'))
        self.assertLess(block.index('second'), block.index('first'))

    def test_truncation_marker_is_visible_and_counts_the_dropped_entries(self):
        rows = _rows(*[f'{i:03d} ' + 'x' * 290 for i in range(30)])
        block, ids = render_knowledge_block(rows)
        kept = block.count('\n- ')
        dropped = len(rows) - kept
        self.assertGreater(dropped, 0, 'fixture must exceed the budget')
        self.assertIn(
            f'[knowledge truncated: {dropped} entries over budget — trim in the Knowledge tab]',
            block,
        )
        self.assertEqual(len(ids), kept)

    def test_truncation_cuts_at_an_entry_boundary(self):
        rows = _rows(*[f'{i:03d} ' + 'x' * 290 for i in range(30)])
        block, ids = render_knowledge_block(rows)
        body = block.split('\n[knowledge truncated')[0]
        # Every surviving bullet is a WHOLE entry — no half sentence anywhere.
        bullets = [l[2:] for l in body.split('\n')[1:]]
        self.assertEqual(bullets, [r['text'] for r in rows[: len(bullets)]])
        self.assertEqual(ids, [r['id'] for r in rows[: len(bullets)]])

    def test_budget_is_respected_and_the_marker_lives_outside_it(self):
        rows = _rows(*[f'{i:03d} ' + 'x' * 290 for i in range(30)])
        block, _ids = render_knowledge_block(rows)
        body = block.split('\n[knowledge truncated')[0]
        self.assertLessEqual(len(body), KB_MAX_INJECT_CHARS)
        # A marker that can itself be truncated away is the silent failure the cap exists
        # to prevent, so it is appended outside the budget and must always survive.
        self.assertTrue(block.endswith('trim in the Knowledge tab]'))

    def test_a_kb_inside_budget_carries_no_marker(self):
        block = render_knowledge(_rows('a', 'b', 'c'))
        self.assertNotIn('truncated', block)

    def test_dropping_one_entry_does_not_cherry_pick_smaller_later_ones(self):
        # The rendered prefix must stay the author's own top-N: once an entry does not
        # fit, everything after it is dropped too. Otherwise the injected list silently
        # reorders itself by length, which is not an ordering any human chose.
        rows = _rows(*[f'{i:03d} ' + 'x' * 290 for i in range(30)] + ['tiny'])
        block, ids = render_knowledge_block(rows)
        self.assertNotIn('tiny', block)
        self.assertNotIn(rows[-1]['id'], ids)


# ───────────────────────── ORM half: blessed-only ────────────────────────────
class BlessedOnlyTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.project = Project.objects.create(name='P', owner=self.user)
        self.other = Project.objects.create(name='Q', owner=self.user)

    def test_only_blessed_entries_are_injected(self):
        _entry(self.project, self.user, 'blessed one', position=0)
        _entry(
            self.project,
            self.user,
            'proposed one',
            position=1,
            status=ProjectKnowledge.Status.PROPOSED,
        )
        _entry(
            self.project,
            self.user,
            'retired one',
            position=2,
            status=ProjectKnowledge.Status.RETIRED,
        )
        block, ids = project_knowledge_block(self.project)
        self.assertIn('blessed one', block)
        self.assertNotIn('proposed one', block)
        self.assertNotIn('retired one', block)
        self.assertEqual(len(ids), 1)

    def test_entries_render_in_position_order_not_creation_order(self):
        _entry(self.project, self.user, 'third', position=9)
        _entry(self.project, self.user, 'first', position=1)
        _entry(self.project, self.user, 'second', position=4)
        block, _ = project_knowledge_block(self.project)
        self.assertEqual(block, f'{KB_HEADING}\n- first\n- second\n- third')

    def test_another_projects_knowledge_never_leaks(self):
        _entry(self.other, self.user, 'other project intent')
        self.assertEqual(project_knowledge_block(self.project), ('', []))
