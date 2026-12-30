"""Messages waiting in one chat merge into one run only when one person asked them all: a run
reads its sources as its asker (`agents_sources.actor_of`), so two Slack senders never share one.

    infra/scripts/backend_tests.sh devtools.tests.test_asker_access_inbox
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_asker_access_inbox
"""

from django.test import SimpleTestCase

from .. import agents_inbox, outside_people
from ..models import AgentEvent

Source = AgentEvent.Source


def slack(ref, text='hi', **payload):
    said = outside_people.claim('slack', ref, ref, '', True) if ref else None
    return AgentEvent(source=Source.SLACK, text=text, run={'reply_to': {'channel': 'C1'}},
                      payload={**payload, **({'invoker': said} if said else {})})  # fmt: skip


class Merging(SimpleTestCase):
    def test_two_slack_askers_never_fold_into_one_run(self):
        waiting = [slack('U1'), slack('U2'), slack('U1')]
        self.assertEqual(agents_inbox.take(waiting), waiting[:1])

    def test_one_askers_messages_still_merge(self):
        waiting = [slack('U1'), slack('U1'), slack('U2')]
        self.assertEqual(agents_inbox.take(waiting), waiting[:2])

    def test_a_message_naming_nobody_never_joins_a_persons(self):
        waiting = [slack('U1'), slack(None)]
        self.assertEqual(agents_inbox.take(waiting), waiting[:1])

    def test_app_members_are_told_apart_as_before(self):
        a = [AgentEvent(source=Source.APP, text='x', sent_by_id=i) for i in (1, 1, 2)]
        self.assertEqual(agents_inbox.take(a), a[:2])

    def test_the_asker_key(self):
        self.assertEqual(agents_inbox.asker(slack('U1')), (None, 'slack', 'U1'))
        self.assertEqual(
            agents_inbox.asker(AgentEvent(source=Source.APP, sent_by_id=4)), (4, '', '')
        )
