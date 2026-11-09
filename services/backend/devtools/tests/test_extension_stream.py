"""The stream and the ENVELOPE ticket a build hands the coding agent.

One Build = one stream = one branch = one reused PR — and, since EVIDENCE_THROUGH_PLAN
§4, ONE envelope ticket (`EXT-<build_id>`) carrying the whole evidence objective. The
branch-fidelity tests below are PRESERVED from the resolver era: `delivery_base` and
`ensure_stream` are byte-for-byte the same code, and the bugs their docstrings recount
(work forked off a tree the marks were never read from) were paid for once already.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_stream
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.db import IntegrityError

from devtools.extension import arc as extension_arc
from devtools.extension import stream as extension_stream
from devtools.models import DevToolsTicket, ExtensionBuild
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class EnvelopeTests(ArcTestCase):
    def _build(self):
        return self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))

    def test_the_envelope_id_is_the_contract_shape(self):
        build = self._build()
        ticket = extension_stream.mint_envelope(build, 'do the thing')
        self.assertEqual(ticket.id, f'EXT-{build.build_id}')
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED)
        self.assertEqual(ticket.stream_id, build.stream_id)
        self.assertEqual(ticket.what_to_do, 'do the thing')

    def test_minting_twice_returns_the_same_ticket(self):
        build = self._build()
        first = extension_stream.mint_envelope(build, 'objective')
        again = extension_stream.mint_envelope(build, 'objective')
        self.assertEqual(first.id, again.id)
        self.assertEqual(DevToolsTicket.objects.count(), 1)

    def test_an_envelope_in_another_project_is_refused_not_reused(self):
        """`build_id` is unique per PROJECT and the ticket PK is global. A colliding id
        must fail loudly — attaching this build's work to somebody else's ticket would be
        a tenancy leak wearing an idempotency hat."""
        from django.contrib.auth.models import User

        from devtools.models import Project

        build = self._build()
        other_user = User.objects.create(username='someone-else')
        other = Project.objects.create(owner=other_user, name='theirs', github_repo='o/t')
        DevToolsTicket.objects.create(
            id=f'EXT-{build.build_id}',
            project=other,
            owner=other_user,
            status='queued',
            what_to_do='squatting',
            acceptance_criteria=[],
        )
        with self.assertRaises(IntegrityError):
            extension_stream.mint_envelope(build, 'objective')

    def test_a_build_id_too_long_for_a_ticket_fails_with_a_sentence(self):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['build_id'] = body['idempotency_key'] = 'bld_' + 'x' * 40
        build = self.build_row(body)
        with self.assertRaises(IntegrityError) as caught:
            extension_stream.mint_envelope(build, 'objective')
        self.assertIn('too long', str(caught.exception))

    def test_the_queue_steps_branch_setting_reaches_delivery(self):
        """The node's own `branch` cfg is rank 1 in `delivery_base` — the same rank the
        resolve node's branch had, now carried by the only node left."""
        build = self._build()
        extension_arc.claim(build)
        extension_arc.queue_step(build, {'branch': 'hotfix/1.1'})
        build.refresh_from_db()
        self.assertEqual(build.stream.delivery_base_branch, 'hotfix/1.1')


class DeliveryBaseBranchTests(ArcTestCase):
    """THE BUG THESE PRESERVE: the tree the marks were read from and the tree the work
    lands on diverged. `ensure_stream` set `base_branch` — the work branch — and nothing
    else, so a designer who picked `release/2.0` got an agent forked off `main`, opening
    its pull request into `main`.

    Unreachable before the picker: `contentScript` always sent `branch_source: 'default'`,
    so `branch_for` returned '' and the two trees were the same one by accident.
    """

    def _build(self, branch, source):
        body = packet([entry('e_1', ['t_1'])], ['t_1'])
        body['site'] = {'origin': body['site']['origin'], 'branch': branch}
        if source:
            body['site']['branch_source'] = source
        return self.build_row(body)

    def test_a_chosen_branch_is_what_the_work_forks_off(self):
        build = self._build('release/2.0', 'user_selected')
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, 'release/2.0')

    def test_a_branch_remembered_per_domain_counts_as_chosen(self):
        """A choice made once is still a choice — `CHOSEN_BRANCH_SOURCES` says so."""
        build = self._build('release/2.0', 'remembered_per_domain')
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, 'release/2.0')

    def test_nobody_choosing_leaves_the_runner_its_own_default(self):
        """'' is not a gap, it is the answer: the runner resolves it to the repo default
        exactly as it does for streams and classic runs."""
        build = self._build('main', 'default')
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, '')

    def test_a_placeholder_branch_with_no_source_is_not_a_choice(self):
        """The retired client filled `site.branch` with the literal 'main' and said
        nothing about where it came from. Anything that will not say it was chosen is
        not a choice."""
        build = self._build('release/2.0', '')
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, '')

    def test_the_steps_setting_beats_the_packet_here_too(self):
        build = self._build('release/2.0', 'user_selected')
        stream = extension_stream.ensure_stream(build, 'hotfix/1.1')
        self.assertEqual(stream.delivery_base_branch, 'hotfix/1.1')

    def test_a_searched_branch_on_the_build_still_reaches_delivery(self):
        """Rank 2 preserved: a build whose column records what was actually read delivers
        onto that tree even when nothing in scope carries the setting."""
        build = self._build('main', 'default')
        build.searched_branch = 'release/2.0'
        build.save(update_fields=['searched_branch'])
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, 'release/2.0')

    def test_a_searched_branch_that_is_just_the_project_default_stays_blank(self):
        build = self._build('main', 'default')
        build.searched_branch = build.project.default_branch or 'main'
        build.save(update_fields=['searched_branch'])
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, '')

    def test_the_packet_choice_still_outranks_what_was_searched(self):
        build = self._build('release/2.0', 'user_selected')
        build.searched_branch = 'some-other-branch'
        build.save(update_fields=['searched_branch'])
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.delivery_base_branch, 'release/2.0')

    def test_the_work_branch_is_still_varic_minted(self):
        """Varic mints the branch the agent pushes to: attaching to a human-owned branch
        has different rules in the runner (no -B, never rebased, delivered by PR). It is
        named off the page the designer marked up — the objective text lives in
        `mint_envelope`'s frame, not this one, and `queue_amend` has none at all."""
        build = self._build('release/2.0', 'user_selected')
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.base_branch, f'runner/feat/pricing-s{stream.id}')

    def test_a_build_with_no_page_path_keeps_the_legacy_minted_name(self):
        build = self._build('release/2.0', 'user_selected')
        build.page_path = ''
        build.save(update_fields=['page_path'])
        stream = extension_stream.ensure_stream(build)
        self.assertEqual(stream.base_branch, f'runner/stream-{stream.id}')

    def test_the_stream_is_still_minted_once(self):
        build = self._build('release/2.0', 'user_selected')
        first = extension_stream.ensure_stream(build)
        again = extension_stream.ensure_stream(build)
        self.assertEqual(first.id, again.id)
        self.assertEqual(again.delivery_base_branch, 'release/2.0')

    def test_the_stream_is_reused_across_the_whole_build(self):
        build = self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)
        tickets = DevToolsTicket.objects.filter(project=self.project)
        self.assertEqual(tickets.count(), 1)
        self.assertEqual({t.stream_id for t in tickets}, {build.stream_id})
