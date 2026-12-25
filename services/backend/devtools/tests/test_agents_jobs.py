"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_jobs"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.utils import timezone

from devtools import (
    agents,
    agents_box,
    agents_jobs,
    agents_slack_reply,
    agents_triggers,
)
from devtools.models import Agent, AgentTrigger, AgentTurn, HostWork, WorkerHost
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase, addressed

Status = AgentTurn.Status


class JobCase(SlackCase):
    def call(self, tool, work=None, **args):
        work = work or self.claim()
        url = f'/api/devtools/host/work/{work}/agent/tools/'
        return self.post(
            url, {'tool': f'mcp__varic__{tool}', 'input': args}, **_bearer(self.box)
        ).json()

    def due(self):
        AgentTrigger.objects.filter(enabled=True).update(
            next_fire_at=timezone.now() - timedelta(minutes=1)
        )
        return agents_triggers.tick()

    def last(self):
        return AgentTurn.objects.order_by('-id').first()

    def done(self, turn, final):
        agents.settle(turn, Status.DONE, final=final)
        turn.refresh_from_db()
        return turn

    def told(self):
        """What the newest run's model reads: its prompt and the answers it builds on."""
        return agents_jobs.told(self.last().trigger_id)


class JobTests(JobCase):
    def test_when_reads_the_forms_an_agent_writes(self):
        self.assertEqual(agents_jobs.when('every 2h'), {'every': 120})
        self.assertEqual(agents_jobs.when('weekdays at 9:00', 'Asia/Kolkata'),
                         {'days': ['mon', 'tue', 'wed', 'thu', 'fri'], 'time': '09:00', 'tz': 'Asia/Kolkata'})  # fmt: skip
        self.assertEqual(agents_jobs.when('0 9 * * 1')['cron'], '0 9 * * 1')
        self.assertIn('at', agents_jobs.when('in 30 minutes'))
        for bad in ('soon', 'in 0m', 'in 40d'):
            with self.assertRaises(ValueError, msg=bad):
                agents_jobs.when(bad)

    def test_a_check_back_runs_fresh_in_its_own_chat_and_reports_back(self):
        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        said = self.call(
            'schedule_run', when='in 10m', prompt='Check CI on PR 790 and say if it passed.'
        )
        self.assertIn('Scheduled job', said['text'])
        self.done(asked, 'Will do.')
        self.assertEqual(self.due(), 1)
        run = self.last()
        self.assertNotEqual(run.session, asked.session)
        self.assertEqual(run.reply_to, asked.reply_to)
        self.assertEqual(run.settings['job']['report_to'], asked.session)
        spec = agents_box.spec(HostWork.objects.get(pk=run.work_id))
        self.assertTrue(spec['fresh'])
        self.assertEqual(spec['history'], [])
        self.assertIn('Check CI on PR 790', spec['prompt'])
        self.assertIn('fresh session', spec['prompt'])
        self.posts.clear()
        self.done(run, 'CI passed.')
        agents_slack_reply.reply(run)
        self.assertEqual(self.posts, [('C9', 'CI passed.', '1.0')])
        report = self.last()
        self.assertEqual((report.session, report.final_text), (asked.session, 'CI passed.'))
        self.assertFalse(AgentTrigger.objects.filter(kind='schedule').exists())
        follow = self.turn('and now?', session=asked.session)
        spec = agents_box.spec(AgentTurn.objects.get(pk=follow['turn_id']).work)
        self.assertIn('your scheduled jobs reported', spec['prompt'])
        self.assertIn('CI passed.', spec['prompt'])

    def test_nothing_new_posts_nothing_and_reports_nothing(self):
        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        self.call('schedule_run', when='every 15m', prompt='See if the deploy finished.')
        self.done(asked, 'ok')
        self.due()
        run = self.done(self.last(), 'NOTHING')
        self.posts.clear()
        agents_slack_reply.reply(run)
        self.assertEqual(self.posts, [])
        self.assertEqual(AgentTurn.objects.filter(session=asked.session).count(), 1)

    def test_a_job_cancelled_from_elsewhere_says_so_in_its_own_thread(self):
        self.trigger('mention')
        self.mention()
        self.call(
            'schedule_run',
            when='weekdays at 09:30',
            tz='Asia/Kolkata',
            prompt='Summarise merged PRs.',
        )
        job = AgentTrigger.objects.get(kind='schedule')
        self.done(AgentTurn.objects.get(), 'Scheduled.')
        self.mention(ts='5.0', text='<@UBOT> cancel the weekday summary')
        work = self.claim()
        self.posts.clear()
        self.assertEqual(
            self.call('schedule_run', work, action='cancel', id=job.id)['text'],
            f'Cancelled job {job.id}.',
        )
        self.assertEqual(len(self.posts), 1)
        channel, text, thread = self.posts[0]
        self.assertEqual((channel, thread), ('C9', '1.0'))
        self.assertEqual(
            text,
            f'Job {job.id} (Weekdays at 09:30: Summarise merged PRs.) was cancelled from another chat.',
        )
        mine = AgentTrigger.objects.create(agent_id=self.agent['id'], kind='schedule',
                                           config={'every': 60, 'prompt': 'Ping', 'session': 99,
                                                   'reply_to': {'channel': 'C9', 'thread_ts': '7.0'}})  # fmt: skip
        self.posts.clear()
        self.assertEqual(self.client.delete(f'/api/agents/triggers/{mine.id}/').status_code, 204)
        self.assertIn('was cancelled from the Triggers page', self.posts[0][1])

    def test_runs_reuse_the_job_chat_and_a_thread_reply_goes_to_the_asking_chat(self):
        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        self.call('schedule_run', when='every 15m', prompt='See if the deploy finished.')
        self.done(asked, 'ok')
        self.due()
        first = self.done(self.last(), 'Still deploying.')
        self.due()
        second = self.done(self.last(), 'NOTHING')
        self.assertEqual(first.session, second.session)
        self.mention(ts='9.0', thread_ts='1.0', text='keep going')
        reply = self.last()
        self.assertEqual(reply.session, asked.session)
        self.assertNotIn('scheduled job', reply.prompt)

    def test_a_job_s_run_cannot_add_jobs_but_keeps_notes_and_cancels(self):
        self.turn()
        self.call('schedule_run', when='every 15m', prompt='See if the deploy finished.')
        job = AgentTrigger.objects.get(kind='schedule')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        work = self.claim()
        more = self.call('schedule_run', work, when='in 5m', prompt='x')
        self.assertIn('cannot add jobs', more['error'])
        kept = self.call('schedule_run', work, action='note', key='seen', value='build 41')
        self.assertEqual(kept['text'], f'Job {job.id}: note seen kept.')
        self.done(self.last(), 'NOTHING')
        self.due()
        self.assertIn('- seen: build 41', self.last().prompt)
        listed = self.call('schedule_run', self.claim(), action='list')
        self.assertIn(f'{job.id}: Every 15 min', listed['text'])
        run = self.last()
        self.assertEqual(
            agents_jobs.tool(run, 'schedule_run', {'action': 'cancel'}), f'Cancelled job {job.id}.'
        )
        run = AgentTurn.objects.get(pk=run.pk)
        with self.assertRaisesMessage(ValueError, 'cannot add jobs'):
            agents_jobs.tool(run, 'schedule_run', {'when': 'in 5m', 'prompt': 'x'})

    def test_a_check_runs_the_agent_only_when_it_changes(self):
        self.turn()
        reads = iter(['200 OK\n[{"state":"COMMENTED"}]'] * 3 + ['200 OK\n[{"state":"APPROVED"}]',
                                                                '502 Bad Gateway\noops'])  # fmt: skip
        with mock.patch('devtools.agents_github.call', side_effect=lambda *a, **k: next(reads)):
            said = self.call('schedule_run', when='every 5m', prompt='Tell me when PR 7 is approved.',
                             check_github='/pulls/7/reviews?per_page=100')  # fmt: skip
            self.assertIn('only when its check changes', said['text'])
            self.done(AgentTurn.objects.get(), 'ok')
            self.assertEqual(self.due(), 0)
            self.assertEqual(self.due(), 0)
            self.assertEqual(self.due(), 1)
            changed = self.last()
            self.assertIn('CHANGED', changed.prompt)
            self.assertIn('+[{"state":"APPROVED"}]', changed.prompt)
            self.assertEqual(self.due(), 0)
        asked = AgentTurn.objects.order_by('id').first()
        self.assertEqual(
            agents_jobs.tool(changed, 'schedule_run', {'action': 'list'}).count('check failing'), 1
        )
        agents_jobs.tool(changed, 'schedule_run', {'action': 'cancel'})
        self.done(changed, 'PR 7 is approved.')
        report = self.last()
        self.assertEqual((report.session, report.final_text), (asked.session, 'PR 7 is approved.'))

    def test_a_change_before_the_first_check_still_counts(self):
        self.turn()
        reads = iter(['200 OK\n{"head":"abc"}', '200 OK\n{"head":"def"}'])
        with mock.patch('devtools.agents_github.call', side_effect=lambda *a, **k: next(reads)):
            self.call(
                'schedule_run',
                when='every 15m',
                prompt='Tell me about new commits.',
                check_github='/pulls/7',
            )
            self.done(AgentTurn.objects.get(), 'ok')
            self.assertEqual(self.due(), 1)
        self.assertIn('+{"head":"def"}', self.last().prompt)

    def test_a_url_check_reads_only_public_addresses_on_the_cloud(self):
        self.turn()
        work = self.claim()
        private = self.call(
            'schedule_run', work, when='every 5m', prompt='x', check_url='http://169.254.169.254/'
        )
        self.assertIn('error', private)
        page = mock.MagicMock(status_code=200)
        page.__enter__.return_value = page
        page.raw.read.return_value = b'v1'
        with mock.patch('requests.get', return_value=page), \
                mock.patch('credentials_core.urlguard.refuse', return_value=None):  # fmt: skip
            ok = self.call(
                'schedule_run', work, when='every 5m', prompt='x', check_url='https://example.com/v'
            )
        self.assertIn('Scheduled job', ok['text'])

    def test_a_job_reads_another_job_s_last_answer(self):
        self.turn()
        work = self.claim()
        self.call('schedule_run', work, when='every 1h', prompt='Collect failing tests.')
        first = AgentTrigger.objects.get(kind='schedule')
        self.call(
            'schedule_run', work, when='every 2h', prompt='Summarise them.', after_job=first.id
        )
        second = AgentTrigger.objects.exclude(pk=first.pk).get(kind='schedule')
        self.done(AgentTurn.objects.get(), 'ok')
        AgentTrigger.objects.filter(pk=second.pk).update(
            next_fire_at=timezone.now() + timedelta(hours=1)
        )
        AgentTrigger.objects.filter(pk=first.pk).update(
            next_fire_at=timezone.now() - timedelta(minutes=1)
        )
        agents_triggers.tick()
        self.done(self.last(), 'test_login fails.')
        AgentTrigger.objects.filter(pk=second.pk).update(
            next_fire_at=timezone.now() - timedelta(minutes=1)
        )
        agents_triggers.tick()
        self.assertIn(f'Job {first.id} last said:\ntest_login fails.', self.told())

    def test_a_repeating_job_sees_its_last_report_unless_it_said_nothing(self):
        self.turn()
        self.call('schedule_run', when='every 1h', prompt='Collect failing tests.')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        self.assertNotIn('Your last report', self.told())
        self.done(self.last(), 'Three tests fail.')
        self.due()
        self.assertIn('Your last report (do not repeat it):\nThree tests fail.', self.told())
        self.done(self.last(), 'NOTHING')
        self.due()
        self.assertNotIn('Your last report', self.told())

    def test_a_runs_last_report_reaches_its_model_and_is_not_kept_as_its_prompt(self):
        self.turn()
        self.call('schedule_run', when='every 1h', prompt='Collect failing tests.')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        self.done(self.last(), 'Three tests fail.')
        self.due()
        self.assertNotIn('Three tests fail.', self.last().prompt)
        run = self.last()
        while self.claim() != run.work_id:
            pass  # the earlier runs' work, settled without the box
        url = f'/api/devtools/host/work/{run.work_id}/agent/'
        spec = self.client.get(url, **_bearer(self.box)).json()
        self.assertIn('Your last report (do not repeat it):\nThree tests fail.', spec['prompt'])

    def test_a_long_last_report_keeps_its_head_and_its_conclusion(self):
        self.turn()
        self.call('schedule_run', when='every 1h', prompt='Collect failing tests.')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        self.done(self.last(), 'HEAD ' + 'x' * 20000 + ' CONCLUSION')
        self.due()
        prompt = self.told()
        self.assertIn('HEAD', prompt)
        self.assertTrue(prompt.count('CONCLUSION'))
        self.assertRegex(prompt, r'\[… \d+ chars left out …\]')
        self.assertLess(len(prompt), 12000)

    def test_a_job_that_stops_itself_saying_nothing_still_says_it_stopped(self):
        self.trigger('mention')
        self.mention()
        self.call('schedule_run', when='every 5m', prompt='Ping when CI is green.')
        job = AgentTrigger.objects.get(kind='schedule')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        run = self.last()
        agents_jobs.tool(run, 'schedule_run', {'action': 'cancel'})
        run = self.done(run, 'NOTHING')
        self.posts.clear()
        agents_slack_reply.reply(run)
        self.assertEqual(self.posts, [('C9', f'Job {job.id} (Every 5 min) has stopped.', '1.0')])

    def test_a_repeating_job_says_why_at_its_first_failure_and_is_paused_at_the_third(self):
        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        self.call('schedule_run', when='every 5m', prompt='Ping when CI is green.')
        job = AgentTrigger.objects.get(kind='schedule')
        self.done(asked, 'ok')

        def run(status, **kw):
            self.due()
            agents.settle(self.last(), status, **kw)
            turn = self.last()
            turn.refresh_from_db()
            job.refresh_from_db()
            return turn

        texts = [
            agents_jobs.failed_text(run(Status.FAILED, error='boom'), 'boom') for _ in range(3)
        ]
        self.assertEqual(texts[:2], ['boom', None])
        self.assertIn('failed 3 times in a row, so it is paused', texts[2])
        self.assertIn('Last: boom', texts[2])
        self.assertFalse(job.enabled)
        self.assertEqual(self.due(), 0)

    def test_a_once_job_that_fails_tells_its_thread_though_its_trigger_is_gone(self):
        self.trigger('mention')
        self.mention()
        self.call('schedule_run', when='in 10m', prompt='Check CI.')
        self.done(AgentTurn.objects.get(), 'ok')
        self.due()
        run = self.last()
        agents.settle(run, Status.FAILED, error='boom')
        run.refresh_from_db()
        self.assertFalse(AgentTrigger.objects.filter(kind='schedule').exists())
        self.assertEqual(agents_jobs.failed_text(run, 'boom'), 'boom')

    def test_a_once_job_for_an_offline_box_waits_for_it_and_fires_once(self):
        self.trigger('mention')
        self.mention()
        self.call('schedule_run', when='in 10m', prompt='Check CI.')
        self.done(AgentTurn.objects.get(), 'ok')
        gone = timezone.now() - timedelta(days=1)
        WorkerHost.objects.filter(pk=self.box.pk).update(last_seen_at=gone)
        self.assertEqual(self.due(), 1)  # its run waits for the box (R916)
        self.assertEqual(self.last().work.state, HostWork.State.QUEUED)
        self.assertFalse(AgentTrigger.objects.get(kind='schedule').enabled)

    def test_a_good_run_resets_the_count_of_failures_in_a_row(self):
        self.trigger('mention')
        self.mention()
        self.call('schedule_run', when='every 5m', prompt='Ping when CI is green.')
        job = AgentTrigger.objects.get(kind='schedule')
        self.done(AgentTurn.objects.get(), 'ok')
        for status in (Status.FAILED, Status.FAILED, Status.DONE, Status.FAILED, Status.FAILED):
            self.due()
            agents.settle(self.last(), status, final='ok' if status == Status.DONE else '')
        job.refresh_from_db()
        self.assertTrue(job.enabled)
        self.assertEqual(agents_jobs.failed_text(self.last(), 'boom'), None)

    def test_a_quiet_job_says_nothing_in_slack_but_its_answer_is_kept(self):
        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        self.call('schedule_run', when='every 5m', prompt='Collect open PR titles.', quiet=True)
        self.done(asked, 'ok')
        self.due()
        run = self.done(self.last(), 'Fix login; Add search')
        self.assertNotIn('posted in its Slack thread', run.prompt)
        self.posts.clear()
        agents_slack_reply.reply(run)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.last().final_text, 'Fix login; Add search')

    def test_typed_in_the_app_a_slack_chat_keeps_its_thread_for_tools_not_for_the_answer(self):
        self.trigger('mention')
        self.mention()
        first = self.done(AgentTurn.objects.get(), 'Looked.')
        self.turn('post on slack that we are good', session=first.session)
        typed = self.last()
        self.assertEqual((typed.reply_to, typed.settings['slack_thread']), ({}, first.reply_to))
        spec = agents_box.spec(HostWork.objects.get(pk=typed.work_id))
        self.assertIn('slack', spec['varic_tools'])
        self.assertIn('jobs', spec['varic_tools'])
        self.assertIn('your answer is shown here only', spec['prompt'])
        self.assertIn('Never say you did something', spec['agent']['instructions'])
        self.assertIn('these tools in this turn: slack_read_thread', spec['agent']['instructions'])
        self.assertIn('schedule_run, run_in_background', spec['agent']['instructions'])
        self.assertNotIn('slack_thread', spec['agent'])
        typed = self.done(typed, 'Done.')
        self.posts.clear()
        agents_slack_reply.reply(typed)
        self.assertEqual(self.posts, [])


class BackgroundTests(JobCase):
    def test_a_background_command_s_end_is_the_chat_s_next_message(self):
        from devtools import agents_background

        self.trigger('mention')
        self.mention()
        asked = AgentTurn.objects.get()
        work = self.claim()
        said = self.call('run_in_background', work, command='pytest -q', note='tell me what failed',
                         timeout_minutes=30)  # fmt: skip
        self.assertIn('Started background command', said['text'])
        unit = HostWork.objects.get(params__has_key='background')
        self.assertEqual(unit.params['background']['timeout_s'], 1800)
        listed = self.call('run_in_background', work, action='list')
        self.assertIn('pytest -q', listed['text'])
        self.done(asked, 'Started the tests; I will report.')
        spec = agents_box.spec(unit)
        self.assertEqual(spec['background']['command'], 'pytest -q')
        result = SimpleNamespace(ok=True, detail={'exit': 1, 'ended': 'finished', 'output': '1 failed'},
                                 error=None, error_kind='')  # fmt: skip
        agents_box.on_result(unit, result)
        follow = self.last()
        self.assertEqual((follow.session, follow.reply_to), (asked.session, asked.reply_to))
        self.assertIn('finished with exit code 1', follow.prompt)
        self.assertIn('1 failed', follow.prompt)
        self.assertIn('tell me what failed', follow.prompt)
        unit.refresh_from_db()
        self.assertEqual(unit.state, HostWork.State.DONE)
        lost = HostWork.objects.create(project=self.project, kind=HostWork.Kind.AGENTS,
                                       params={**unit.params, 'background': {'command': 'make', 'timeout_s': 60}})  # fmt: skip
        agents_background.on_lost(lost)
        self.assertIn('was lost', addressed()[-1].text)  # it waits for the follow-up's run
        queued = HostWork.objects.create(project=self.project, kind=HostWork.Kind.AGENTS,
                                         params={**unit.params, 'background': {'command': 'sleep 99', 'timeout_s': 60}})  # fmt: skip
        stop = agents_background.tool(
            asked, 'run_in_background', {'action': 'stop', 'id': queued.id}
        )
        self.assertIn('Stopping', stop)
        queued.refresh_from_db()
        self.assertEqual(queued.state, HostWork.State.FAILED)

    def test_starting_one_is_judged_as_the_command_it_runs(self):
        from agents_core import rules

        self.assertEqual(
            rules.decide([], 'mcp__varic__run_in_background', {'command': 'rm -rf build'})[0], 'ask'
        )
        self.assertEqual(
            rules.decide([], 'mcp__varic__run_in_background', {'command': 'npm test'})[0], 'allow'
        )


class AfterJobScopeTests(JobCase):
    def test_a_job_never_reads_another_agent_s_job(self):
        agent = Agent.objects.get(pk=self.agent['id'])
        theirs = AgentTrigger.objects.create(agent=agent, kind='schedule', config={'every': 60})
        AgentTurn.objects.create(agent=agent, trigger=theirs, session=1, prompt='x',
                                 status=Status.DONE, final_text='secret report')  # fmt: skip
        other = Agent.objects.create(workspace=agent.workspace, name='Other',
                                     provider='openrouter', model='m')  # fmt: skip
        mine = AgentTrigger.objects.create(agent=other, kind='schedule',
                                           config={'every': 60, 'after_job': theirs.pk})  # fmt: skip
        self.assertIn(f'Job {theirs.pk} last said:\n(nothing yet)', agents_jobs.told(mine.pk))
