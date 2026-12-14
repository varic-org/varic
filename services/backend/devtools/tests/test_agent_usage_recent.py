"""The usage report's recent runs say what each came to and who started it.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agent_usage_recent
"""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import tag
from django.utils import timezone

from devtools.models import AgentTrigger, AgentUsage
from devtools.tests.test_agent_usage import Status, UsageCase


@tag('desktop')
class RecentRunsTests(UsageCase):
    def run_of(self, status='done', source='ui', gone=False, **turn):
        t = self.mkturn(Status.DONE, source=source, **turn)
        AgentUsage.objects.create(
            agent_id=self.agent['id'], turn=t, session=t.session, source=source, status=status,
            model='m', priced_by='harness', ended_at=timezone.now(), cost_usd=Decimal('1'),
        )  # fmt: skip
        if gone:
            t.delete()
        recent = self.client.get(f'/api/agents/{self.agent["id"]}/usage/', {'days': 7}).json()
        return recent['recent'][0]

    def said(self, **kw):
        r = self.run_of(**kw)
        return r['started_by'], r['outcome']

    def test_a_run_you_sent_shows_its_answers_first_line(self):
        self.assertEqual(self.said(final_text='\n## Posted *notes* to #eng\nmore', sent_by=self.user),
                         ('You', 'Posted notes to eng'))  # fmt: skip

    def test_a_teammates_run_names_them(self):
        mate = User.objects.create_user('dana', 'd@t.com', 'pw', first_name='Dana')
        self.assertEqual(self.said(final_text='ok', sent_by=mate)[0], 'Dana')

    def test_a_failed_run_says_why_and_a_stopped_one_says_stopped(self):
        self.assertEqual(self.said(status='failed', error='npm test exit 1\ntrace')[1],
                         'Failed: npm test exit 1')  # fmt: skip
        self.assertEqual(self.said(status='failed', error='')[1], 'Failed')
        self.assertEqual(self.said(status='cancelled', final_text='half')[1], 'Stopped')

    def test_nothing_to_raise_and_no_answer(self):
        self.assertEqual(self.said(final_text='NOTHING new')[1], 'Nothing to raise')
        self.assertEqual(self.said(final_text='')[1], 'No answer')

    def test_triggers_slack_cli_and_the_scheduled_check(self):
        sched = AgentTrigger.objects.create(agent_id=self.agent['id'], kind='schedule',
                                            config={'prompt': 'p', 'time': '09:00'})  # fmt: skip
        hook = AgentTrigger.objects.create(agent_id=self.agent['id'], kind='webhook', config={})
        self.assertEqual(self.said(source='trigger', trigger=sched, origin='Weekdays at 09:00')[0],
                         'Schedule · Weekdays at 09:00')  # fmt: skip
        self.assertEqual(self.said(source='trigger', trigger=hook, origin='webhook')[0], 'Webhook')
        self.assertEqual(self.said(source='trigger', trigger=hook, origin='GitHub PR #482')[0],
                         'GitHub PR #482')  # fmt: skip
        self.assertEqual(self.said(source='trigger', origin='Slack #support · @raj')[0],
                         '@raj in #support')  # fmt: skip
        self.assertEqual(self.said(source='trigger', origin='Slack DM')[0], 'Slack DM')
        self.assertEqual(self.said(source='cli')[0], 'CLI')
        self.assertEqual(self.said(source='trigger', origin='proactive')[0], 'Scheduled check')

    def test_a_run_whose_turn_was_deleted_still_says_who(self):
        r = self.run_of(source='ui', final_text='ok', gone=True)
        self.assertEqual((r['started_by'], r['outcome'], r['chat_exists']), ('You', '', False))
