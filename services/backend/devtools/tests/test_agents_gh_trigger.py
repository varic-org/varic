"""A GitHub trigger: a webhook whose config names a GitHub event and repo, and runs for only that.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_gh_trigger
"""

from django.test import tag

from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents import AgentCase

PR = {'action': 'opened', 'number': 482, 'repository': {'full_name': 'Acme/Web'},
      'pull_request': {'title': 'Move auth', 'html_url': 'https://github.com/acme/web/pull/482'}}  # fmt: skip


@tag('desktop')
class GitHubTriggerTests(AgentCase):
    def make(self, event='pull_request', repo='acme/web', label=None, **config):
        github = {'event': event, 'repo': repo, **({} if label is None else {'label': label})}
        return self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                   'config': {'github': github, **config}})  # fmt: skip

    def deliver(self, url, body, event='pull_request', delivery='d1'):
        path = url.split('://', 1)[1].split('/', 1)[1]
        return self.post(
            f'/{path}', body, HTTP_X_GITHUB_EVENT=event, HTTP_X_GITHUB_DELIVERY=delivery
        )

    def test_its_event_in_its_repo_starts_a_run_named_for_the_pull_request(self):
        r = self.make()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json()['config']['github'], {'event': 'pull_request', 'repo': 'acme/web'}
        )
        self.client.logout()
        hit = self.deliver(r.json()['url'], PR)
        self.assertEqual(hit.status_code, 202, hit.content)
        turn = AgentTurn.objects.get(pk=hit.json()['turn_id'])
        self.assertEqual(turn.origin, 'GitHub PR #482')
        self.assertIn('pull request #482 "Move auth" was opened in Acme/Web', turn.prompt)

    def test_its_own_prompt_wins_over_the_default(self):
        hit = self.deliver(self.make(prompt='Review #{{number}}').json()['url'], PR)
        self.assertEqual(AgentTurn.objects.get(pk=hit.json()['turn_id']).prompt, 'Review #482')

    def test_another_event_action_repo_or_a_ping_is_skipped(self):
        url = self.make().json()['url']
        for n, (body, event) in enumerate([
            (PR, 'issues'), (PR, 'ping'), (PR, ''), ({**PR, 'action': 'closed'}, 'pull_request'),
            ({**PR, 'repository': {'full_name': 'acme/api'}}, 'pull_request'),
        ]):  # fmt: skip
            hit = self.deliver(url, body, event, delivery=f'd{n}')
            self.assertEqual((hit.status_code, 'skipped' in hit.json()), (200, True), event)
        self.assertFalse(AgentTurn.objects.exists())

    def test_an_issue_and_a_push_to_main(self):
        issue = {
            'action': 'opened',
            'issue': {'number': 7, 'title': 'Bug'},
            'repository': {'full_name': 'acme/web'},
        }
        hit = self.deliver(self.make('issues').json()['url'], issue, 'issues')
        self.assertEqual(AgentTurn.objects.get(pk=hit.json()['turn_id']).origin, 'GitHub issue #7')
        push = {'ref': 'refs/heads/main', 'repository': {'full_name': 'acme/web'}}
        url = self.make('push').json()['url']
        self.assertIn(
            'skipped', self.deliver(url, {**push, 'ref': 'refs/heads/dev'}, 'push', 'p1').json()
        )
        hit = self.deliver(url, push, 'push', 'p2')
        self.assertEqual(
            AgentTurn.objects.get(pk=hit.json()['turn_id']).origin, 'GitHub push to main'
        )

    def test_a_label_added_runs_for_its_own_label_only(self):
        r = self.make('labeled', label='AI-review')
        self.assertEqual(r.status_code, 200, r.content)
        url = r.json()['url']
        labeled = {**PR, 'action': 'labeled', 'label': {'name': 'ai-review'}}
        self.assertIn('skipped', self.deliver(url, PR, delivery='l1').json())
        other = {**labeled, 'label': {'name': 'bug'}}
        self.assertIn('skipped', self.deliver(url, other, delivery='l2').json())
        hit = self.deliver(url, labeled, delivery='l3')
        turn = AgentTurn.objects.get(pk=hit.json()['turn_id'])
        self.assertEqual(turn.origin, 'GitHub PR #482 labeled')
        self.assertIn('the label "ai-review" was added to pull request #482', turn.prompt)
        self.assertIn('A person asks for it now', turn.prompt)
        self.assertEqual(self.make('labeled').status_code, 400)  # no label named
        self.assertEqual(self.make('labeled', label=' ').status_code, 400)
        self.assertEqual(self.make('pull_request', label='x').status_code, 400)

    def test_a_review_asked_for_runs_only_when_the_account_it_acts_as_is_asked(self):
        from unittest import mock

        from django.core.cache import cache

        from devtools import agents_gh_own, agents_github

        url = self.make('review_requested').json()['url']
        asked = {**PR, 'action': 'review_requested', 'requested_reviewer': {'login': 'Acme-Bot'}}
        skipped = {'skipped': 'The reviewer asked is not the account this agent acts as.'}

        def github(login):
            who = mock.Mock(status_code=200, json=lambda: {'login': login})
            return mock.patch.object(agents_gh_own.requests, 'get', return_value=who)

        with mock.patch.object(agents_github, 'token', return_value='tok'):
            cache.clear()
            with github('acme-bot'):
                self.assertIn('skipped', self.deliver(url, PR, delivery='r1').json())
                hit = self.deliver(url, asked, delivery='r2')
                turn = AgentTurn.objects.get(pk=hit.json()['turn_id'])
                self.assertEqual(turn.origin, 'GitHub PR #482 review asked')
                self.assertIn('your review was asked for on pull request #482', turn.prompt)
                someone = {**asked, 'requested_reviewer': {'login': 'maya'}}
                self.assertEqual(self.deliver(url, someone, delivery='r3').json(), skipped)
                team = {**asked, 'requested_reviewer': None, 'requested_team': {'slug': 'core'}}
                self.assertEqual(self.deliver(url, team, delivery='r4').json(), skipped)
            cache.clear()
            down = mock.patch.object(agents_gh_own.requests, 'get',
                                     side_effect=agents_gh_own.requests.ConnectionError())  # fmt: skip
            with down:  # GitHub does not say who the token is: nothing starts
                self.assertEqual(self.deliver(url, asked, delivery='r5').json(), skipped)
        with mock.patch.object(agents_github, 'token', return_value=''):
            self.assertEqual(self.deliver(url, asked, delivery='r6').json(), skipped)

    def test_a_bad_event_or_repo_or_a_non_webhook_is_refused(self):
        self.assertEqual(self.make('release').status_code, 400)
        self.assertEqual(self.make(repo='not a repo').status_code, 400)
        sched = self.post('/api/agents/triggers/', {
            'agent_id': self.agent['id'], 'kind': 'schedule',
            'config': {'prompt': 'p', 'time': '09:00', 'github': {'event': 'push', 'repo': 'a/b'}}})  # fmt: skip
        self.assertEqual(sched.status_code, 400)

    def test_test_it_fills_the_default_prompt_from_the_sample(self):
        tid = self.make().json()['id']
        r = self.post(f'/api/agents/triggers/{tid}/test/', {'payload': PR})
        self.assertIn('"Move auth"', AgentTurn.objects.get(pk=r.json()['turn_id']).prompt)
