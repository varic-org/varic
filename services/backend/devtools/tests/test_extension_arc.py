"""A build's own state: the claim, and the ledger its marks are born into.

  * queueing writes one PENDING ledger row per active mark, each with the page it was
    made on;
  * no mark is gated by its evidence: region ink is queued like every other mark;
  * queueing twice writes nothing twice;
  * a mark whose payload defeats the renderer still appears in the build's message;
  * the claim is a CAS, so a second run of the same build is refused.

There is no model in this suite: the agent that places the marks runs elsewhere.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_arc
"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.extension import agent as extension_agent
from devtools.extension import arc as extension_arc
from devtools.extension import ingest as extension_ingest
from devtools.factories import give_github, vendor_model
from devtools.models import (
    ExtensionBuild,
    ExtensionVerdict,
    Project,
    Workspace,
    WorkspaceMembership,
)

ORIGIN = 'https://app.customer.com'


def target(tid, **over):
    base = {
        'target_id': tid,
        'selectors': {'css': f'div.{tid}', 'css_stable': f'div.{tid}'},
        'identity': {'tag': 'button', 'attributes': {}},
        'text': {'own': f'Upgrade {tid}', 'full': f'Upgrade {tid}'},
        'geometry': {'rect': {'x': 1, 'y': 2, 'w': 30, 'h': 10}},
        'matched_rules': [],
        'crop_asset_id': f'a_{tid}',
    }
    base.update(over)
    return base


def packet(entries, targets, *, capabilities=('devtools_diff', 'recapture', 'region'), assets=None):
    return {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'v': 1,
        'capabilities': list(capabilities),
        'build_id': 'bld_01',
        'idempotency_key': 'bld_01',
        'site': {'origin': ORIGIN, 'branch': 'main'},
        'page': {'url': f'{ORIGIN}/pricing', 'path': '/pricing'},
        'assets': assets
        if assets is not None
        else [{'asset_id': f'a_{t}', 'role': 'crop'} for t in targets],
        'targets': {tid: target(tid) for tid in targets},
        'entries': entries,
    }


def entry(entry_id, target_ids, *, note='tighter', mode='pick', intent=None):
    return {
        'entry_id': entry_id,
        'mode': mode,
        'note': note,
        'targets': list(target_ids),
        'intent': intent
        or {
            'kind': 'style_diff',
            'declarations': [{'property': 'padding', 'before': '16px', 'value': '24px'}],
            'units': 'css-px',
        },
    }


class ArcTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='designer')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            model=vendor_model('anthropic'),
            owner=self.user,
            name='p',
            github_repo='octo/hello',
            workspace=self.workspace,
        )
        give_github(self.project, 'ghp_x')

    def build_row(self, body):
        """The build row as the INGEST would have written it, unqueued. Split out of
        `build_with` so a test can drive ONE step and read what it returned."""
        return ExtensionBuild.objects.create(
            project=self.project,
            created_by=self.user,
            build_id=body['build_id'],
            idempotency_key=body['idempotency_key'],
            origin=ORIGIN,
            page_url=body['page']['url'],
            page_path=body['page']['path'],
            packet=body,
            packet_bytes=len(str(body)),
            # THE INGEST'S OWN ROUTES, not a hand-written copy of them: for an entry whose
            # id is missing or not a string, what the ingest reports and what the packet
            # parser produces are two different names (`extension_ingest.entry_ref`), and
            # a fixture that writes the ids itself can never see it.
            routes=extension_ingest.split_routes(body),
        )

    def build_with(self, body):
        """`body` claimed and queued as a build's start does it, then finished, with no
        agent behind it."""
        build = self.build_row(body)
        extension_arc.claim(build)
        extension_agent._queue(build)
        extension_arc._finish(build, ExtensionBuild.Status.DONE)
        build.refresh_from_db()
        return build


class QueueMintsTheLedgerTests(ArcTestCase):
    def _mixed_build(self):
        """One picked mark and one region of ink."""
        body = packet(
            [
                entry('e_1', ['t_1']),
                entry('e_2', ['t_2', 't_3'], mode='region', intent={'kind': 'ink'}),
            ],
            ['t_1', 't_2', 't_3'],
        )
        return self.build_with(body)

    def test_every_mark_gets_a_pending_ledger_row(self):
        build = self._mixed_build()
        rows = list(ExtensionVerdict.objects.filter(build=build).order_by('id'))
        self.assertEqual([r.entry_id for r in rows], ['e_1', 'e_2'])
        self.assertEqual(
            {r.decision for r in rows},
            {ExtensionVerdict.Decision.PENDING},
            'a mark was born in some state other than pending',
        )
        self.assertEqual({r.route_path for r in rows}, {'/pricing'})
        self.assertEqual(build.status, ExtensionBuild.Status.DONE)
        self.assertEqual(build.failure_reason, '')

    def test_the_message_names_every_mark_by_its_key(self):
        build = self.build_row(
            packet(
                [
                    entry('e_1', ['t_1']),
                    entry('e_2', ['t_2'], mode='region', intent={'kind': 'ink'}),
                ],
                ['t_1', 't_2'],
            )
        )
        text = extension_agent._queue(build)
        self.assertIn('MARK 1 of 2', text)
        self.assertIn('MARK 2 of 2', text)
        self.assertIn(extension_agent.KEY_LINE.format('e_1'), text)
        self.assertIn(extension_agent.KEY_LINE.format('e_2'), text)

    def test_queueing_again_writes_no_second_row(self):
        build = self._mixed_build()
        rows = ExtensionVerdict.objects.filter(build=build).count()
        extension_agent._queue(build)
        self.assertEqual(ExtensionVerdict.objects.filter(build=build).count(), rows)

    def test_a_mark_whose_payload_defeats_the_renderer_is_still_in_the_message(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        from devtools.extension import objective as extension_objective

        with mock.patch.object(
            extension_objective, '_block', side_effect=RuntimeError('unrenderable mark')
        ):
            text = extension_agent._queue(build)
        self.assertIn(extension_agent.KEY_LINE.format('e_1'), text)


class ClaimTests(ArcTestCase):
    def test_the_claim_is_a_cas_so_a_second_run_is_refused(self):
        build = self.build_row(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertTrue(extension_arc.claim(build))
        self.assertFalse(extension_arc.claim(build))
