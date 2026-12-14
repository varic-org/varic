import os
from datetime import datetime, timedelta
from decimal import Decimal
from importlib import import_module
from zoneinfo import ZoneInfo

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.test import tag
from django.utils import timezone

from devtools import agents
from devtools.models import Agent, AgentTurn, AgentUsage
from devtools.tests.test_cloud_agents import AgentCase
from llm_core.catalog.pricing import MODEL_CACHE_READ_PRICING, MODEL_PRICING

PricedBy = AgentUsage.PricedBy
Status = AgentTurn.Status
KOLKATA = ZoneInfo('Asia/Kolkata')


@tag('desktop')
class UsageCase(AgentCase):
    def mkturn(self, status=Status.RUNNING, **fields):
        fields.setdefault('session', 1)
        return AgentTurn.objects.create(
            agent_id=self.agent['id'], prompt='hi', status=status, **fields
        )

    def settle(self, turn=None, status=Status.DONE, final='ok', usage=None, **fields):
        turn = turn or self.mkturn(**fields)
        agents.settle(turn, status, final, None, usage)
        return turn

    def rows(self):
        return AgentUsage.objects.filter(agent_id=self.agent['id'])


@tag('desktop')
class LedgerTests(UsageCase):
    def test_a_settled_turn_yields_one_row_and_settling_again_adds_none(self):
        usage = {'input': 100, 'cached': 40, 'output': 7, 'cost': 0.5, 'model': 'm'}
        turn = self.settle(usage=usage)
        self.settle(turn, Status.FAILED)
        row = self.rows().get()
        self.assertEqual((row.turn_id, row.status, row.model), (turn.pk, 'done', 'm'))
        self.assertEqual(
            (row.input_tokens, row.cached_input_tokens, row.output_tokens), (100, 40, 7)
        )
        self.assertEqual((row.session, row.source), (1, 'ui'))

    def test_a_turn_cancelled_before_it_ran_is_not_a_run_and_a_late_result_adds_none(self):
        turn = self.mkturn(Status.QUEUED)
        agents.settle(turn, Status.CANCELLED)
        agents.settle(turn, Status.DONE, 'late', None, {'input': 9})
        self.assertFalse(self.rows().exists())

    def test_a_turn_stopped_here_replies_once_and_takes_the_box_s_usage_when_it_comes(self):
        turn = self.mkturn(reply_to={'channel': 'C1', 'thread_ts': '1.0'})
        with self.captureOnCommitCallbacks() as replies:
            agents.settle(turn, Status.FAILED, error='Stopped.')
            agents.settle(turn, Status.DONE, 'late', None, {'input': 9, 'output': 2})
        self.assertEqual(len(replies), 1)
        row = self.rows().get()
        self.assertEqual((row.status, row.input_tokens, row.output_tokens), ('failed', 9, 2))

    def test_a_running_turn_that_settles_without_usage_is_a_run_of_zero_tokens(self):
        turn = self.settle(status=Status.FAILED, final='', usage=None)
        row = self.rows().get()
        self.assertEqual((row.turn_id, row.status, row.input_tokens, row.output_tokens),
                         (turn.pk, 'failed', 0, 0))  # fmt: skip
        self.assertEqual((row.cost_usd, row.priced_by), (None, PricedBy.NONE))

    def test_a_found_nothing_turn_and_a_review_turn_keep_their_row_when_the_chat_goes(self):
        quiet = self.settle(final='NOTHING', origin='proactive', session=2, usage={'input': 5})
        review = self.settle(source='review', session=3, usage={'input': 6})
        for turn in (quiet, review):
            self.assertFalse(AgentTurn.objects.filter(pk=turn.pk).exists())
        kept = sorted(self.rows().values_list('input_tokens', 'turn_id'))
        self.assertEqual(kept, [(5, None), (6, None)])

    def test_the_harness_cost_wins_codex_is_priced_from_the_catalog_and_unknown_is_not(self):
        self.settle(usage={'input': 1000, 'output': 10, 'cost': 0.25, 'model': 'gpt-5.6-sol'})
        self.settle(usage={'input': 2000, 'cached': 1000, 'output': 100, 'model': 'gpt-5.6-sol'})
        self.settle(usage={'input': 5, 'model': 'nobody-knows'})
        harness, catalog, none = self.rows().order_by('id')
        rate_in, rate_out = MODEL_PRICING['gpt-5.6-sol']
        rate_read = MODEL_CACHE_READ_PRICING.get('gpt-5.6-sol', rate_in)
        self.assertEqual((harness.cost_usd, harness.priced_by), (Decimal('0.25'), PricedBy.HARNESS))
        self.assertEqual(
            (catalog.cost_usd, catalog.priced_by),
            ((1000 * rate_in + 1000 * rate_read + 100 * rate_out) / 10**6, PricedBy.CATALOG),
        )
        self.assertEqual((none.cost_usd, none.priced_by), (None, PricedBy.NONE))

    def test_a_harness_cost_of_zero_is_no_price_not_free(self):
        self.settle(usage={'input': 1000, 'output': 10, 'cost': 0, 'model': 'gpt-5.6-sol'})
        self.settle(usage={'input': 1000, 'output': 10, 'cost': 0, 'model': 'nobody-knows'})
        catalog, none = self.rows().order_by('id')
        self.assertEqual(catalog.priced_by, PricedBy.CATALOG)
        self.assertEqual((none.cost_usd, none.priced_by), (None, PricedBy.NONE))

    def test_a_malformed_usage_still_settles_the_turn(self):
        turn = self.settle(usage={'input': 'lots', 'model': 'm'})
        self.assertEqual(AgentTurn.objects.get(pk=turn.pk).status, Status.DONE)
        self.assertFalse(self.rows().exists())

    def test_the_turns_chosen_model_names_a_run_whose_harness_did_not(self):
        self.settle(usage={'input': 1000}, settings={'model': 'gpt-5.6-luna'})
        self.assertEqual(self.rows().get().model, 'gpt-5.6-luna')

    def test_deleting_the_agent_deletes_its_rows(self):
        self.settle(usage={'input': 1})
        Agent.objects.filter(pk=self.agent['id']).delete()
        self.assertFalse(AgentUsage.objects.exists())


@tag('desktop')
class ReportTests(UsageCase):
    def setUp(self):
        super().setUp()
        self.url = f'/api/agents/{self.agent["id"]}/usage/'

    def row(self, ended, **fields):
        turn = self.mkturn(Status.DONE)
        defaults = {
            'agent_id': self.agent['id'], 'turn': turn, 'session': 1, 'source': 'ui',
            'status': 'done', 'model': 'm', 'priced_by': 'harness', 'ended_at': ended,
            'duration_ms': 1000, 'input_tokens': 10, 'output_tokens': 5,
            'cost_usd': Decimal('1'),
        }  # fmt: skip
        return AgentUsage.objects.create(**{**defaults, **fields})

    def get(self, **params):
        return self.client.get(self.url, {'days': 7, 'tz': 'Asia/Kolkata', **params})

    def test_the_report_has_totals_per_run_a_zero_filled_daily_and_the_groups(self):
        now = timezone.now()
        self.row(now, status='failed', source='trigger', cost_usd=None, priced_by='none', model='')
        self.row(now - timedelta(days=2), cost_usd=Decimal('3'), model='big')
        self.row(now - timedelta(days=40))
        body = self.get().json()
        self.assertEqual((body['days'], body['tz']), (7, 'Asia/Kolkata'))
        self.assertEqual(
            body['totals'],
            {'runs': 2, 'failed': 1, 'cost_usd': 3.0, 'unpriced_runs': 1, 'input_tokens': 20,
             'cached_input_tokens': 0, 'output_tokens': 10},
        )  # fmt: skip
        self.assertEqual(body['per_run'], {'cost_usd': 3.0, 'tokens': 15.0, 'duration_ms': 1000.0})
        self.assertEqual(len(body['daily']), 7)
        self.assertEqual(sum(d['runs'] for d in body['daily']), 2)
        self.assertEqual(sum(d['cost_usd'] for d in body['daily']), 3.0)
        self.assertEqual(body['daily'][-1]['date'], datetime.now(KOLKATA).date().isoformat())
        self.assertEqual(body['daily'][-1]['failed'], 1)
        self.assertEqual([(m['model'], m['cost_usd']) for m in body['by_model']],
                         [('big', 3.0), ('', None)])  # fmt: skip
        self.assertEqual({s['source']: s['cost_usd'] for s in body['by_source']},
                         {'ui': 3.0, 'trigger': None})  # fmt: skip
        self.assertEqual({s['source']: s['runs'] for s in body['by_source']},
                         {'ui': 1, 'trigger': 1})  # fmt: skip
        first = body['recent'][0]
        self.assertEqual((first['status'], first['cost_usd'], first['chat_exists']),
                         ('failed', None, True))  # fmt: skip

    def test_a_run_that_spent_nothing_is_not_an_unpriced_run_and_is_a_failure(self):
        now = timezone.now()
        self.row(now, status='failed', input_tokens=0, output_tokens=0, cost_usd=None,
                 priced_by='none')  # fmt: skip
        self.row(now, cost_usd=Decimal('2'))
        body = self.get().json()
        self.assertEqual((body['totals']['runs'], body['totals']['failed']), (2, 1))
        self.assertEqual(body['totals']['unpriced_runs'], 0)
        self.assertEqual(body['per_run']['cost_usd'], 2.0)

    def test_a_run_lands_on_the_day_it_ended_in_the_viewers_zone(self):
        ended = datetime(2026, 10, 11, 1, 30, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.row(ended)

        def runs(tz):
            return {d['date']: d['runs'] for d in self.get(days=90, tz=tz).json()['daily']}

        self.assertEqual(runs('UTC')['2026-10-10'], 1)
        self.assertEqual(runs('Asia/Kolkata')['2026-10-11'], 1)

    def test_an_old_zone_name_is_read_as_its_current_one(self):
        # Chrome on a Mac in India reports "Asia/Calcutta"; Postgres 16 on Debian 13 refused it.
        ended = datetime(2026, 10, 11, 1, 30, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.row(ended)
        got = self.get(days=90, tz='Asia/Calcutta')
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()['tz'], 'Asia/Kolkata')
        self.assertEqual({d['date']: d['runs'] for d in got.json()['daily']}['2026-10-11'], 1)
        self.assertEqual(self.get(tz='US/Eastern').json()['tz'], 'America/New_York')

    def test_an_empty_agent_reports_nulls_and_a_full_zero_series(self):
        body = self.get(days=90).json()
        self.assertEqual(body['per_run'], {'cost_usd': None, 'tokens': None, 'duration_ms': None})
        self.assertEqual((len(body['daily']), body['totals']['runs'], body['recent']), (90, 0, []))

    def test_a_row_whose_chat_was_deleted_says_so(self):
        self.row(timezone.now()).turn.delete()
        self.assertFalse(self.get().json()['recent'][0]['chat_exists'])

    def test_an_invisible_agent_is_a_404_and_a_bad_range_or_zone_is_a_400(self):
        self.assertEqual(self.get(days=8).status_code, 400)
        self.assertEqual(self.get(tz='Mars/Base').status_code, 400)
        self.assertEqual(self.get(tz='../etc').status_code, 400)
        self.client.force_login(User.objects.create_user('other', 'o@t.com', 'pw'))
        self.assertEqual(self.get().status_code, 404)


@tag('desktop')
class BackfillTests(UsageCase):
    def test_settled_turns_with_usage_get_rows_and_a_second_run_adds_none(self):
        usage = {'input': 4, 'output': 1, 'cost': 2, 'model': 'm'}
        done = self.mkturn(Status.DONE, ended_at=timezone.now(), usage=usage)
        self.mkturn(Status.DONE, ended_at=timezone.now(), usage={})
        self.mkturn(Status.RUNNING, usage={'input': 1})
        backfill = import_module('devtools.migrations.0160_backfill_agent_usage').backfill
        backfill(django_apps, None)
        backfill(django_apps, None)
        row = self.rows().get()
        self.assertEqual(
            (row.turn_id, row.input_tokens, row.cost_usd, row.priced_by),
            (done.pk, 4, Decimal('2'), PricedBy.HARNESS),
        )

    def test_a_turn_with_unreadable_usage_is_skipped_and_the_rest_are_filled(self):
        self.mkturn(Status.DONE, ended_at=timezone.now(), usage={'input': 'lots', 'model': 'm'})
        self.mkturn(Status.DONE, ended_at=timezone.now(), usage={'cost': 'free', 'input': 1})
        good = self.mkturn(Status.DONE, ended_at=timezone.now(), usage={'input': 3, 'cost': 1})
        backfill = import_module('devtools.migrations.0160_backfill_agent_usage').backfill
        with self.assertLogs('devtools.migrations.0160_backfill_agent_usage', 'WARNING'):
            backfill(django_apps, None)
        self.assertEqual(list(self.rows().values_list('turn_id', flat=True)), [good.pk])
