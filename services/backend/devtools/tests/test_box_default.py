"""A workspace's default box is a live one whenever it can be.

Real box e2e #4 (2026-09-27): a new server connected with "Use this box" on while the default
sat offline, the default stayed on the dead box, and the next new project landed there.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_default
"""

from devtools import box_rpc, boxes
from devtools.factories import mint_host, repos_listed
from devtools.models import Workspace

from . import test_box_rpc as rpc
from .test_boxes import BoxesTestCase


class DefaultFollowsALiveBox(BoxesTestCase):
    def setUp(self):
        super().setUp()
        repos_listed(self)
        box_rpc._client = rpc.FakeRedis()
        self.addCleanup(setattr, box_rpc, '_client', None)
        self.first = self._create('first')
        self.dead = self.first.box  # minted with the first project, never connected
        self.assertIsNone(self._default(), 'a box that never connected is no default')

    def _default(self):
        return Workspace.objects.values_list('default_box_id', flat=True).get(pk=self.ws.pk)

    def _live(self, name):
        host, _ = mint_host(self.ws, name=name)
        box_rpc._client.set(box_rpc.LIVE.format(host.id), 'conn', ex=45)
        return host

    def test_a_server_that_connects_becomes_the_default_when_the_default_is_offline(self):
        web = self._live('web-03')
        boxes.box_arrived(web.id)  # its channel's hello (`boxlink/app.py`)
        self.assertEqual(self._default(), web.id)

    def test_the_next_new_project_lands_on_a_live_box(self):
        web = self._live('web-03')
        second = self._create('second')
        self.assertEqual((second.box_id, self._default()), (web.id, web.id))

    def test_use_this_box_on_a_new_server_makes_it_the_default(self):
        web = self._live('web-03')
        res = self.client.patch(
            f'/api/devtools/projects/{self.first.id}/box/',
            data={'box_id': web.id},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()['is_default'])

    def test_a_live_default_is_left_alone(self):
        box_rpc._client.set(box_rpc.LIVE.format(self.dead.id), 'conn', ex=45)
        boxes.box_arrived(self.dead.id)
        self.assertEqual(self._default(), self.dead.id)
        web = self._live('web-03')
        boxes.box_arrived(web.id)
        self.assertEqual(self._default(), self.dead.id)

    def test_with_nothing_live_the_default_stays_where_it_is(self):
        other, _ = mint_host(self.ws, name='also-dead')
        boxes.box_arrived(other.id)
        self.assertIsNone(self._default())
