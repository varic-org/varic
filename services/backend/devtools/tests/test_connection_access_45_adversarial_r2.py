"""Adversarial, round 2: ways a person still reads what a limited connection returned after
the first fix round (steps 4 and 5). Each test names one hole; it FAILS while the hole is open.
The MCP server and the model are faked; the rows, the seam, the routes and the box door are real.

    infra/scripts/backend_tests.sh devtools.tests.test_connection_access_45_adversarial_r2
"""

from django.test import tag

from agentbuilder.models import Connection, ConnectionGrant

from .. import agents_jobs
from ..factories import public_dns
from ..models import AgentTrigger, AgentTurn
from .test_connection_access import member
from .test_connection_access_45_adversarial import _Box
from .test_connection_hiding import SECRET
from .test_connection_hiding_chat import _Shared, dialled, queried, stamp

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

HTTP = {'transport': 'http', 'url': 'https://mcp.logs.dev/mcp'}


class NativeSessionHoldsUnfinishedTurns(_Box):
    """`self.used` read Linear but did not finish: the box still saved its native session
    (host_agent/agent_unit.py saves `harness.session_id` in `finally`), raw tool output in it.
    `agents_box.spec` reads only DONE turns for both `left` and `carry`."""

    def test_a_turn_after_a_stopped_linear_turn_is_not_resumed_for_someone_who_may_not_see_it(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(status='cancelled')
        spec = self.spec_for(self.other)
        self.assertTrue(spec['fresh'], "other's turn resumes the session holding Linear's output")

    def test_a_turn_after_a_failed_linear_turn_is_not_resumed_for_someone_who_may_not_see_it(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(status='failed')
        spec = self.spec_for(self.other)
        self.assertTrue(spec['fresh'], "other's turn resumes the session holding Linear's output")

    def test_a_resumed_turn_after_a_failed_linear_turn_carries_its_stamp(self):
        AgentTurn.objects.filter(pk=self.used.pk).update(status='failed')
        spec = self.spec_for(self.granted)
        later = AgentTurn.objects.get(pk=spec['turn_id'])
        if spec['fresh']:
            return  # not resumed: the raw output is not fed, nothing to carry
        self.assertIn(self.linear.pk, later.used_sources,
                      'resumed with Linear output in the session, stamped without it')  # fmt: skip


class JobNotesCarryItOut(_Box):
    """A job's notes are put in every run's prompt and listed with its config to every member;
    `schedule_run` `add` is refused after a person-only source, `note` is not."""

    def setUp(self):
        super().setUp()
        self.job = AgentTrigger.objects.create(agent=self.row, kind='schedule', config={
            'every': 3600, 'prompt': 'Report checkout', 'session': 40, 'reply_to': {},
        })  # fmt: skip

    def test_a_note_written_from_a_chat_that_used_a_person_only_source_does_not_leak(self):
        turn = AgentTurn.objects.create(agent=self.row, session=self.session, prompt='note it',
                                        sent_by=self.granted, status='running')  # fmt: skip
        try:
            agents_jobs.tool(turn, 'schedule_run', {
                'action': 'note', 'id': self.job.pk, 'key': 'last', 'value': SECRET,
            })  # fmt: skip
        except ValueError:
            return  # refused, as add and memory are: the hole is closed
        self.job.refresh_from_db()
        self.assertNotIn(SECRET, agents_jobs.run_prompt(self.job) or '',
                         'the sender-less run (and its stored prompt) reads Linear data')  # fmt: skip
        self.client.force_login(self.other)
        listed = self.client.get('/api/agents/triggers/').json()
        self.assertNotIn(SECRET, str(listed), "the job's notes list Linear data to everyone")


class JobPromptStoresTheLastReport(_Box):
    """`run_prompt` puts the last report in the next run's PROMPT, which is stored on that turn
    and never hidden; the run is fresh, so nothing carries the report's stamp onto it."""

    def test_a_run_prompt_built_from_a_sentry_report_does_not_outlive_the_agents_access(self):
        job = AgentTrigger.objects.create(agent=self.row, kind='schedule', config={
            'every': 3600, 'prompt': 'Report checkout', 'session': 40, 'reply_to': {},
        })  # fmt: skip
        AgentTurn.objects.create(agent=self.row, session=40, prompt='Report checkout', trigger=job,
                                 status='done', final_text=SECRET,
                                 used_sources=[self.sentry.pk])  # fmt: skip
        self.assertIn(
            SECRET, agents_jobs.told(job.pk)
        )  # the agent was given Sentry: fed raw, rightly
        text = agents_jobs.run_prompt(job)  # what the run keeps as its prompt
        run2 = AgentTurn.objects.create(agent=self.row, session=40, prompt=text, trigger=job,
                                        status='done', final_text='Same as before.')  # fmt: skip
        ConnectionGrant.objects.filter(connection=self.sentry, agent=self.row).delete()
        report = AgentTurn.objects.filter(session=40, used_sources=[self.sentry.pk]).get()
        self.assertEqual(self.read(self.other, report)['hidden_by'], ['Sentry'])  # hidden now
        got = self.read(self.other, run2)
        self.assertNotIn(SECRET, str(got), "the next run's stored prompt still shows Sentry data")


@tag('desktop')
class AiChatStampAtTheEnd(_Shared):
    """An answer's stamp must be the rows its calls went to, read when they were dialled: whatever
    changes to the row after it was read must not unstamp the answer."""

    def setUp(self):
        super().setUp()
        self.carol, carols = member(self.ws, 'carol')
        self.logs = Connection.objects.create(workspace=self.ws, owner=self.ann, integration='http',
                                              name='Logs', public_config=dict(HTTP),
                                              access=Connection.Access.RESTRICTED)  # fmt: skip
        self.grant = ConnectionGrant.objects.create(connection=self.logs, membership=carols)
        self.runtime = dialled(
            self.ws, self.carol, self.logs
        )  # the turn read it; the test changes it after

    def stamped(self):
        return stamp(self.carol, self.ws, self.runtime)

    def test_the_baseline_stamps_it(self):
        self.assertEqual(self.stamped(), [self.logs.pk])

    def test_a_source_turned_off_during_the_turn_is_still_stamped(self):
        Connection.objects.filter(pk=self.logs.pk).update(enabled=False)
        self.assertIn(self.logs.pk, self.stamped(), 'turned off mid-turn: its answer is unstamped')

    def test_a_source_renamed_during_the_turn_is_still_stamped(self):
        Connection.objects.filter(pk=self.logs.pk).update(name='Logs (prod)')
        self.assertIn(self.logs.pk, self.stamped(), 'renamed mid-turn: its answer is unstamped')

    def test_a_source_whose_access_was_taken_from_the_author_during_the_turn_is_still_stamped(self):
        self.grant.delete()
        self.assertIn(self.logs.pk, self.stamped(),
                      'access taken mid-turn: the answer it already read is unstamped')  # fmt: skip


@tag('desktop')
class AiChatDatabaseNames(_Shared):
    """Databases carry no `#<id>` suffix (`chat_tool.databases`): a name read back after the turn
    cannot tell two rows of one name apart, nor a database from a source of its name."""

    def stamped(self, name):
        """The send ticked only the limited row of that name and queried `name`."""
        ticked = Connection.objects.filter(workspace=self.ws, name=name, integration='database',
                                           access=Connection.Access.RESTRICTED)  # fmt: skip
        return stamp(self.ann, self.ws, None, queried(self.ws, self.ann, ticked, name))

    def test_a_limited_database_sharing_an_open_databases_name_is_stamped(self):
        Connection.objects.create(workspace=self.ws, owner=self.ann, integration='database',
                                  name='Prod')  # fmt: skip
        limited = Connection.objects.create(workspace=self.ws, owner=self.ann,
                                            integration='database', name='Prod',
                                            access=Connection.Access.RESTRICTED)  # fmt: skip
        # A send that ticked only `limited` queries it (`databases_for` narrows to the ticked
        # rows), and the log says 'Prod'.
        self.assertIn(limited.pk, self.stamped('Prod'), "the limited 'Prod' read is unstamped")

    def test_a_limited_database_sharing_an_open_sources_name_is_stamped(self):
        Connection.objects.create(workspace=self.ws, owner=self.ann, integration='http',
                                  name='Prod', public_config=dict(HTTP))  # fmt: skip
        limited = Connection.objects.create(workspace=self.ws, owner=self.ann,
                                            integration='database', name='Prod',
                                            access=Connection.Access.RESTRICTED)  # fmt: skip
        self.assertIn(
            limited.pk, self.stamped('Prod'), 'the database read is stamped as the source'
        )
