"""Quality guardrails (postmortem prevention).

Guardrail #1 — ticket-spec safety lint: block destructive migration directives.
Guardrail #2 — same-file parallel guard: never claim two same-file tickets into one batch.

The pure-lint tests need no DB. The create-time + claim tests are Django TestCases
needing the Postgres `db` host; they're skipped/error locally where `db` is unreachable,
run them in the backend container / CI (mirror test_claim_gate).

Run:
    cd backend && DJANGO_SETTINGS_MODULE=config.settings \
        ../.venv/bin/python -m unittest devtools.tests.test_quality_guardrails -v
"""

import os
import unittest

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from devtools.api import (
    _select_disjoint_file_subset,
    _ticket_target_files,
    lint_ticket_spec,
)
from devtools.factories import mkproject
from devtools.models import (
    DevToolsTicket,
    Run,
    RunnerToken,
)


# ---------------------------------------------------------------------------
# Guardrail #1 — pure lint (no DB)
# ---------------------------------------------------------------------------
class LintTicketSpecTests(unittest.TestCase):
    """lint_ticket_spec returns (blocks, warns). Block = hard 400; warn = note only."""

    def _blocks(self, what, ac=None):
        return lint_ticket_spec(what, ac or [])[0]

    def _warns(self, what, ac=None):
        return lint_ticket_spec(what, ac or [])[1]

    # --- MUST BLOCK: unambiguous destructive migration directives -------------
    def test_block_ge138_delete_prior_files_reemit(self):
        # Real GE-138 text.
        self.assertTrue(
            self._blocks(
                'Delete all prior rulebook-related migration files if they are '
                'tangled and re-emit a clean initial migration instead.'
            )
        )

    def test_block_reemit_clean_initial_migration(self):
        self.assertTrue(self._blocks('re-emit a clean initial migration'))

    def test_block_get_rid_of_old_migration(self):
        self.assertTrue(self._blocks('get rid of the old migration and start over'))

    def test_block_squash_numbered_migrations(self):
        self.assertTrue(self._blocks('squash the 0041 and 0042 migrations into one'))

    def test_block_rewrite_existing_numbered_migration(self):
        self.assertTrue(self._blocks('rewrite the existing 0041 migration'))

    def test_block_delete_migration_files(self):
        self.assertTrue(self._blocks('Delete migration files 0040 through 0042.'))

    def test_block_consolidate_applied_migrations(self):
        self.assertTrue(self._blocks('Consolidate applied migrations for the app.'))

    def test_block_in_acceptance_criteria(self):
        self.assertTrue(
            self._blocks(
                'Clean up the schema.', ['All prior migrations are deleted and re-emitted.']
            )
        )

    def test_block_drop_table(self):
        self.assertTrue(self._blocks('Drop the users table and start fresh.'))

    def test_block_drop_column(self):
        self.assertTrue(self._blocks('Drop column legacy_id from the model.'))

    # --- MUST NOT BLOCK: UI/data nouns named "migration" → warn, not block -----
    def test_no_block_remove_migration_banner(self):
        self.assertEqual(self._blocks('remove the migration banner from the UI'), [])
        self.assertTrue(self._warns('remove the migration banner from the UI'))

    def test_no_block_remove_banner_migrations_page(self):
        self.assertEqual(self._blocks('remove the banner from the migrations page'), [])

    def test_no_block_rewrite_migration_widget_copy(self):
        self.assertEqual(self._blocks('rewrite the migration status widget copy'), [])

    def test_no_block_purge_migrations_log_table(self):
        self.assertEqual(
            self._blocks('purge stale entries from the migrations log table on a cron'), []
        )

    def test_no_block_delete_row_from_migrations_table(self):
        self.assertEqual(self._blocks('delete the row from the migrations table'), [])

    # --- already-OK set: no block AND no warn ---------------------------------
    def test_clean_add_migration(self):
        self.assertEqual(
            lint_ticket_spec(
                'Add a new migration adding a `priority` field to DevToolsTicket.', []
            ),
            ([], []),
        )

    def test_clean_run_migrations(self):
        self.assertEqual(lint_ticket_spec('run migrations', []), ([], []))

    def test_clean_reset_form(self):
        self.assertEqual(lint_ticket_spec('reset the form', []), ([], []))

    def test_clean_purge_cache(self):
        self.assertEqual(lint_ticket_spec('purge the cache', []), ([], []))

    def test_clean_drop_support(self):
        self.assertEqual(lint_ticket_spec('drop support for X', []), ([], []))

    def test_clean_delete_user_row(self):
        self.assertEqual(
            lint_ticket_spec("delete the user's row on account deletion", []), ([], [])
        )

    def test_clean_drop_table_with_forward_migration(self):
        self.assertEqual(
            lint_ticket_spec('Drop the table via a new migration that backs up data first.', []),
            ([], []),
        )

    def test_clean_empty_inputs(self):
        self.assertEqual(lint_ticket_spec('', []), ([], []))
        self.assertEqual(lint_ticket_spec('', None), ([], []))


# ---------------------------------------------------------------------------
# Guardrail #2 — target-file extraction + disjoint selection (no DB)
# ---------------------------------------------------------------------------
class _FakeTicket:
    def __init__(self, tid, what_to_do='', acceptance_criteria=None):
        self.id = tid
        self.what_to_do = what_to_do
        self.acceptance_criteria = acceptance_criteria or []


class TargetFilesTests(unittest.TestCase):
    def test_extracts_paths_from_what_to_do(self):
        t = _FakeTicket('A', 'Edit backend/devtools/api/__init__.py to add a route.')
        self.assertIn('backend/devtools/api/__init__.py', _ticket_target_files(t))

    def test_extracts_ts_and_tsx(self):
        t = _FakeTicket('A', 'Update frontend/src/services/devtoolsService.ts and Page.tsx.')
        files = _ticket_target_files(t)
        self.assertIn('frontend/src/services/devtoolsService.ts', files)
        self.assertIn('Page.tsx', files)

    def test_extracts_from_acceptance_criteria(self):
        t = _FakeTicket('A', 'Do work.', ['config/settings.py is updated'])
        self.assertIn('config/settings.py', _ticket_target_files(t))

    def test_empty_when_no_paths(self):
        t = _FakeTicket('A', 'Refactor the claim logic for clarity.')
        self.assertEqual(_ticket_target_files(t), set())

    def test_a_page_url_is_not_a_source_file(self):
        # Extension tickets carry `MARKED ON: <page>`. `:` is not in the path class, so the
        # match started after `https:` and every ticket from one page claimed the same
        # phantom file — a whole build then batched one mark at a time.
        t = _FakeTicket(
            'A',
            'Apply one change the designer marked on https://demo.acme.com/pricing.html.\n'
            'WHERE: src/Header.tsx:12 (element)',
        )
        self.assertEqual(_ticket_target_files(t), {'src/Header.tsx'})

    def test_a_page_path_is_not_a_source_file(self):
        # Same defect without a scheme: `page_of` falls back to `page_path`, which is
        # rooted at the site, not the repo.
        t = _FakeTicket('A', 'Marked on /pricing.html. Edit src/Footer.tsx.')
        self.assertEqual(_ticket_target_files(t), {'src/Footer.tsx'})

    def test_two_marks_on_one_page_in_different_files_still_batch(self):
        a = _FakeTicket('A', 'MARKED ON: https://demo.acme.com/pricing.html\nEdit src/Header.tsx')
        b = _FakeTicket('B', 'MARKED ON: https://demo.acme.com/pricing.html\nEdit src/Footer.tsx')
        self.assertEqual([t.id for t in _select_disjoint_file_subset([a, b])], ['A', 'B'])

    def test_a_page_url_WITH_A_PORT_is_not_a_source_file(self):
        """FOUND BY A REAL BUILD, not by reading the regex.

        Dropping matches that start with `/` closes the portless URL, because `:` is absent
        from the path class so the match begins at the `//` of `//demo.acme.com/...`. Put a
        PORT in and the colon lands later: the match restarts *after* it and comes out as
        `8899/demo.html` — no leading slash, and so kept as though it were a repo path.
        A live build against the project's own fixture site produced exactly that.
        """
        t = _FakeTicket('A', 'Marked on http://localhost:8899/demo.html\nWHERE: src/Header.tsx:2')
        self.assertEqual(_ticket_target_files(t), {'src/Header.tsx'})

    def test_two_marks_on_one_ported_page_in_different_files_still_batch(self):
        """The consequence, and the reason the port case is not cosmetic: both tickets claim
        `8899/demo.html`, so the greedy disjoint pass drops the second and one build becomes
        one runner Run — one pull request — per mark."""
        a = _FakeTicket('A', 'MARKED ON: http://localhost:8899/demo.html\nEdit src/Header.tsx')
        b = _FakeTicket('B', 'MARKED ON: http://localhost:8899/demo.html\nEdit src/Footer.tsx')
        self.assertEqual([t.id for t in _select_disjoint_file_subset([a, b])], ['A', 'B'])

    def test_a_real_repo_path_is_still_kept(self):
        """The guard must not eat the thing it exists to find."""
        t = _FakeTicket(
            'A', 'Edit services/backend/devtools/api/__init__.py and apps/web/src/App.tsx.'
        )
        self.assertEqual(
            _ticket_target_files(t),
            {'services/backend/devtools/api/__init__.py', 'apps/web/src/App.tsx'},
        )


class DisjointSubsetTests(unittest.TestCase):
    def test_same_file_collision_keeps_first_only(self):
        a = _FakeTicket('A', 'Edit backend/devtools/api/__init__.py: add helper.')
        b = _FakeTicket('B', 'Edit backend/devtools/api/__init__.py: add route.')
        sel = _select_disjoint_file_subset([a, b])
        self.assertEqual([t.id for t in sel], ['A'])

    def test_disjoint_files_both_kept(self):
        a = _FakeTicket('A', 'Edit backend/devtools/api/__init__.py.')
        b = _FakeTicket('B', 'Edit frontend/src/App.tsx.')
        sel = _select_disjoint_file_subset([a, b])
        self.assertEqual([t.id for t in sel], ['A', 'B'])

    def test_empty_file_set_never_conflicts(self):
        a = _FakeTicket('A', 'Refactor with no file named.')
        b = _FakeTicket('B', 'Also refactor, no file named.')
        sel = _select_disjoint_file_subset([a, b])
        self.assertEqual([t.id for t in sel], ['A', 'B'])

    def test_partial_overlap_third_disjoint_kept(self):
        a = _FakeTicket('A', 'Edit backend/devtools/api/__init__.py.')
        b = _FakeTicket('B', 'Edit backend/devtools/api/__init__.py too.')  # collides w/ A → skip
        c = _FakeTicket('C', 'Edit backend/devtools/models.py.')  # disjoint → keep
        sel = _select_disjoint_file_subset([a, b, c])
        self.assertEqual([t.id for t in sel], ['A', 'C'])


# ---------------------------------------------------------------------------
# DB-GATED: create-time enforcement (Guardrail #1)
# ---------------------------------------------------------------------------
class CreateTicketLintTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='gl1')
        self.client.force_login(self.user)
        self.project = mkproject(
            owner=self.user,
            name='p',
            github_repo='octo/hello',
        )

    def _create(self, what_to_do, acceptance_criteria):
        return self.client.post(
            f'/api/devtools/tickets/?project_id={self.project.id}',
            data={
                'type': 'feature',
                'prerequisites': [],
                'what_to_do': what_to_do,
                'acceptance_criteria': acceptance_criteria,
                'notes': '',
            },
            content_type='application/json',
        )

    def test_create_destructive_migration_creates_with_constraint(self):
        # No longer a hard 400 — the ticket is created with the forward-only
        # migration-safety constraint baked into its notes.
        resp = self._create('Delete all prior migrations and re-emit a clean one.', [])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DevToolsTicket.objects.count(), 1)
        t = DevToolsTicket.objects.get()
        self.assertIn('MIGRATION SAFETY (auto-added by guardrail)', t.notes)
        self.assertIn('Migrations are forward-only', t.notes)

    def test_create_normal_ticket_allowed(self):
        resp = self._create('Add a new migration with a priority field.', ['migration applies'])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DevToolsTicket.objects.count(), 1)
        # No spurious guardrail note on a clean ticket.
        self.assertNotIn(
            'MIGRATION SAFETY (auto-added by guardrail)', DevToolsTicket.objects.get().notes or ''
        )

    def test_create_migration_banner_no_spurious_note(self):
        # UI noun "migration banner" → warn-tier, but the create path is still
        # non-blocking and should not inject the migration constraint as a block.
        resp = self._create('remove the migration banner from the UI', [])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(DevToolsTicket.objects.count(), 1)

    def test_batch_destructive_creates_all_with_constraint(self):
        resp = self.client.post(
            f'/api/devtools/tickets/batch/?project_id={self.project.id}',
            data={
                'conversation_id': 'c1',
                'tickets': [
                    {
                        'what_to_do': 'Add a field.',
                        'acceptance_criteria': [],
                        'prerequisites': [],
                        'notes': '',
                    },
                    {
                        'what_to_do': 'Squash the existing migrations.',
                        'acceptance_criteria': [],
                        'prerequisites': [],
                        'notes': '',
                    },
                    {
                        'what_to_do': 'Delete migration files 0040 through 0042.',
                        'acceptance_criteria': [],
                        'prerequisites': [],
                        'notes': '',
                    },
                ],
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        # All three created — none rejected.
        self.assertEqual(DevToolsTicket.objects.count(), 3)
        constrained = [
            t
            for t in DevToolsTicket.objects.all()
            if 'MIGRATION SAFETY (auto-added by guardrail)' in (t.notes or '')
        ]
        # The two destructive-migration tickets carry the constraint; the clean one does not.
        self.assertEqual(len(constrained), 2)


# ---------------------------------------------------------------------------
# DB-GATED: claim-time disjoint selection (Guardrail #2)
# ---------------------------------------------------------------------------
@override_settings(CREDENTIAL_RUN_GATE_ENFORCED=False)
class ClaimDisjointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='gc1')
        self.project = mkproject(
            owner=self.user,
            name='p',
            github_repo='octo/hello',
        )
        self.token = RunnerToken.objects.create(project=self.project)

    def _ticket(self, tid, what_to_do, status='queued'):
        return DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.user,
            status=status,
            what_to_do=what_to_do,
            acceptance_criteria=[],
        )

    def _claim(self):
        return self.client.get(
            '/api/devtools/runner/next-job-v2/',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )

    def _finish_run(self):
        # Mark in-flight run done so per-user/global caps don't block the next claim,
        # and mark its claimed tickets done so they don't get re-claimed.
        for run in Run.objects.filter(status=Run.Status.RUNNING):
            run.status = Run.Status.DONE
            run.save(update_fields=['status'])
        for t in DevToolsTicket.objects.filter(status='in_progress'):
            t.status = 'done'
            t.save(update_fields=['status'])

    def test_same_file_tickets_claimed_one_at_a_time(self):
        self._ticket('T-1', 'Edit backend/devtools/api/__init__.py: add A.')
        self._ticket('T-2', 'Edit backend/devtools/api/__init__.py: add B.')

        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['ticket_ids'], ['T-1'])
        self.assertEqual(DevToolsTicket.objects.get(id='T-1').status, 'in_progress')
        self.assertEqual(DevToolsTicket.objects.get(id='T-2').status, 'queued')

        self._finish_run()
        resp2 = self._claim()
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()['ticket_ids'], ['T-2'])

    def test_disjoint_file_tickets_claimed_together(self):
        self._ticket('T-1', 'Edit backend/devtools/api/__init__.py.')
        self._ticket('T-2', 'Edit frontend/src/App.tsx.')
        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(set(resp.json()['ticket_ids']), {'T-1', 'T-2'})

    def test_empty_file_set_tickets_unaffected(self):
        self._ticket('T-1', 'Refactor claim logic, no file named.')
        self._ticket('T-2', 'Refactor session logic, no file named.')
        resp = self._claim()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(set(resp.json()['ticket_ids']), {'T-1', 'T-2'})


if __name__ == '__main__':
    unittest.main()
