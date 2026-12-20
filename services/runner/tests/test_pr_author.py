"""A pull request opens as Varic, or from the connected account with the reason said -- once,
from each of the three places that open one.

`gh` and the control plane are fakes; every `gh` call is recorded with the token it ran on.

    PYTHONPATH=services python -m unittest runner.tests.test_pr_author -v
"""

import contextlib
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import requests

from runner import main
from runner.pr_naming import requested_line

pr_author = main._seam_module('pr_author')

OWN, VARIC = 'ghp_connected-account-token', 'ghs_varics-own-token'
URL = 'https://github.com/acme/web/pull/7'
SERVER = ('https://varic.test', {'Authorization': 'Bearer rt'})
NOT_INSTALLED = 'Varic isn’t installed on this repository.'
NOTE = f'Opened from the connected account. {NOT_INSTALLED}'


class Hub:
    """GitHub as `gh` sees it: at most one open pull request, and who may open it."""

    def __init__(self, refuses=(), lost=(), open_url=''):
        self.refuses, self.lost, self.open_url = refuses, lost, open_url
        self.calls, self.opened = [], 0

    def run(self, args, env=None, **_):
        if args[0] != 'gh':
            return SimpleNamespace(returncode=0, stdout='', stderr='')
        token = env['GH_TOKEN']
        self.calls.append((args[2], token))
        if args[2] == 'view':
            return SimpleNamespace(
                returncode=0 if self.open_url else 1, stdout=self.open_url, stderr=''
            )
        self.body = args[args.index('--body') + 1]
        self.repo = args[args.index('--repo') + 1]
        if token in self.refuses or self.open_url:
            return SimpleNamespace(returncode=1, stdout='', stderr=f'refused {token}')
        self.open_url, self.opened = URL, self.opened + 1
        if token in self.lost:  # GitHub opened it and the answer never arrived
            return SimpleNamespace(returncode=1, stdout='', stderr='timeout')
        return SimpleNamespace(returncode=0, stdout=URL + '\n', stderr='')

    def creates(self):
        return [token for what, token in self.calls if what == 'create']


def answer(code=200, **body):
    return mock.Mock(status_code=code, json=lambda: body)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = io.StringIO()

    @contextlib.contextmanager
    def world(self, hub, plane):
        post = {'side_effect': plane} if isinstance(plane, Exception) else {'return_value': plane}
        with (
            mock.patch('subprocess.run', hub.run),
            mock.patch('shutil.which', return_value='/usr/bin/gh'),
            mock.patch.object(requests, 'post', **post) as self.post,
            contextlib.redirect_stdout(self.out),
        ):
            yield

    def create(self, hub, plane, server=SERVER, data=None):
        with self.world(hub, plane):
            return pr_author.create(
                repo='acme/web', title='t', body='b', head='feat/x', base='main', token=OWN,
                server=server, data={'job_id': 5} if data is None else data,
            )  # fmt: skip


class CreateTests(_Base):
    def test_varics_token_opens_it_and_is_used_for_nothing_else(self):
        hub = Hub()
        self.assertEqual(self.create(hub, answer(token=VARIC, note='')), (URL, '', ''))
        self.assertEqual(hub.calls, [('create', VARIC)])
        self.assertNotIn(VARIC, os.environ.values())
        self.assertNotIn(VARIC, self.out.getvalue())

    def test_the_server_is_told_the_work_and_never_the_repository(self):
        self.create(Hub(), answer(token=VARIC), data={'job_id': 5, 'github_repo': 'other/x'})
        self.assertEqual(self.post.call_args.kwargs['json'], {'job_id': 5})
        self.assertEqual(self.post.call_args.kwargs['headers'], SERVER[1])

    def test_no_token_opens_from_the_connected_account_with_the_servers_reason(self):
        hub = Hub()
        url, note, _ = self.create(hub, answer(token='', note=NOT_INSTALLED))
        self.assertEqual((url, note), (URL, NOTE))
        self.assertEqual(hub.calls, [('create', OWN)])

    def test_the_connected_account_setting_and_an_older_server_say_nothing(self):
        for plane in (answer(token='', note=''), answer(404)):
            hub = Hub()
            self.assertEqual(self.create(hub, plane)[:2], (URL, ''))
            self.assertEqual(hub.calls, [('create', OWN)])

    def test_a_server_that_fails_or_never_answers_is_said(self):
        for plane in (answer(500), answer(409), requests.Timeout('x')):
            hub = Hub()
            url, note, _ = self.create(hub, plane)
            self.assertEqual((url, note), (URL, pr_author.LEAD + pr_author.NO_ANSWER))
            self.assertEqual(hub.creates(), [OWN])

    def test_refused_as_varic_is_retried_once_from_the_connected_account(self):
        hub = Hub(refuses=(VARIC,))
        url, note, _ = self.create(hub, answer(token=VARIC))
        self.assertEqual((url, note), (URL, pr_author.LEAD + pr_author.REFUSED))
        self.assertEqual(hub.creates(), [VARIC, OWN])
        self.assertEqual(hub.opened, 1)
        self.assertNotIn(VARIC, self.out.getvalue())

    def test_opened_as_varic_but_the_answer_was_lost_opens_no_second_one(self):
        hub = Hub(lost=(VARIC,))
        self.assertEqual(self.create(hub, answer(token=VARIC)), (URL, '', ''))
        self.assertEqual((hub.creates(), hub.opened), ([VARIC], 1))

    def test_both_refused_reports_githubs_words_and_no_note(self):
        hub = Hub(refuses=(VARIC, OWN))
        url, note, stderr = self.create(hub, answer(token=VARIC))
        self.assertEqual((url, note, stderr), ('', '', f'refused {OWN}'))
        self.assertEqual(hub.creates(), [VARIC, OWN])


class OpenerTests(_Base):
    """The three places, each on the same three answers."""

    DATA = {
        'job_id': 5,
        'stream_id': 9,
        'base_branch': 'feat/x',
        'default_branch': 'main',
        'ticket_ids': ['T-1'],
        'ticket_titles': ['Add subtract'],
        'requested_by': 'Sam Rivera',
    }
    CREDS = {'github_token': OWN, 'github_repo': 'acme/web', 'default_branch': 'main'}

    def finished_run(self):
        status, notes, _, url = main._delivery_mod.deliver_to_github(
            status='done', branch='feat/x', worktree_path=self.tmp.name, data=self.DATA,
            ticket_ids=['T-1'], delivery_mode='pr', is_local_delivery=False, pr_base='main',
            has_github_creds=True, cred_github_token=OWN, cred_github_repo='acme/web',
            cred_default_branch='main', server=SERVER,
        )  # fmt: skip
        return status == 'done', url, pr_author.note_in(notes)

    def retried_delivery(self):
        out = main._mergecell_mod._redeliver.deliver_again(
            self.DATA, self.tmp.name, self.CREDS, SERVER
        )
        return out['outcome'] == 'delivered', out['pr_url'], out.get('pr_note', '')

    def shipped_branch(self):
        out = main._ship_pull_request(
            self.tmp.name, 'feat/x', 'main', self.CREDS, SERVER, self.DATA
        )
        url = URL if URL in out['note'] else ''
        return out['outcome'] == 'shipped', url, NOTE if NOTE in out['note'] else ''

    def openers(self):
        return (self.finished_run, self.retried_delivery, self.shipped_branch)

    def test_each_opens_as_varic_and_names_who_asked(self):
        for opener in self.openers():
            with self.subTest(opener.__name__):
                hub = Hub()
                with self.world(hub, answer(token=VARIC, note='')):
                    self.assertEqual(opener(), (True, URL, ''))
                self.assertEqual(hub.calls, [('view', OWN), ('create', VARIC)])
                self.assertTrue(hub.body.startswith('Requested by Sam Rivera in Varic\n\n'))
                self.assertEqual(hub.repo, 'acme/web')

    def test_each_falls_back_and_says_why(self):
        for opener in self.openers():
            with self.subTest(opener.__name__):
                hub = Hub()
                with self.world(hub, answer(token='', note=NOT_INSTALLED)):
                    self.assertEqual(opener(), (True, URL, NOTE))
                self.assertEqual(hub.creates(), [OWN])

    def test_each_leaves_an_open_pull_request_alone(self):
        for opener in self.openers():
            with self.subTest(opener.__name__):
                hub = Hub(open_url=URL)
                with self.world(hub, answer(token=VARIC)):
                    self.assertEqual(opener(), (True, URL, ''))
                self.assertEqual(hub.calls, [('view', OWN)])
                self.post.assert_not_called()

    def test_a_branch_only_delivery_never_asks(self):
        with self.world(Hub(), answer(token=VARIC)):
            main._delivery_mod.deliver_to_github(
                status='done', branch='feat/x', worktree_path=self.tmp.name, data=self.DATA,
                ticket_ids=['T-1'], delivery_mode='branch', is_local_delivery=False,
                pr_base='main', has_github_creds=True, cred_github_token=OWN,
                cred_github_repo='acme/web', cred_default_branch='main', server=SERVER,
            )  # fmt: skip
        self.post.assert_not_called()

    def test_the_note_is_reported_with_a_retried_delivery(self):
        with self.world(Hub(), answer(token='', note=NOT_INSTALLED)):
            result = main._mergecell_mod._redeliver.deliver_again(
                self.DATA, self.tmp.name, self.CREDS, SERVER
            )
        with mock.patch.object(main, '_post_with_retry', return_value=True) as post:
            main._mergecell_mod._post_merge_op_result('http://x', {}, 9, 'deliver', result)
        self.assertEqual(post.call_args.kwargs['json']['pr_note'], NOTE)

    def test_the_note_is_reported_with_the_job(self):
        batch = SimpleNamespace(errors={}, files={})
        for notes, sent in (([NOTE], NOTE), (['something else'], None)):
            with mock.patch.object(main, '_post_with_retry', return_value=True) as post:
                main._report_mod.report_jobs(
                    job_ids=[5], ticket_ids=['T-1'], status='done', batch_result=batch,
                    delivery_error=None, delivery_notes=notes, pr_url=URL, recalled={},
                    log_text='', python_logs={}, base_url='http://x', headers={},
                )  # fmt: skip
            self.assertEqual(post.call_args_list[0].kwargs['json'].get('pr_note'), sent)


class RequestedByTests(unittest.TestCase):
    def test_a_name_is_only_ever_a_name(self):
        for typed, shown in (
            ('Sam Rivera, Zoë O’Neil-Smith', 'Sam Rivera, Zoë O’Neil-Smith'),
            ('sam@acme.test', 'sam'),
            ('@octocat Sam', 'Sam'),
            ('Sam <!-- [x](http://evil.test) #12 `rm`\nFixes: y', None),
            ('', ''),
            (None, ''),
            ('@everyone', ''),
            ('***', ''),
        ):
            line = requested_line(typed)
            if shown is None:
                self.assertNotRegex(line, r'[<>\[\]()#@`:/\n]|\w\.\w')
            else:
                self.assertEqual(line, f'Requested by {shown} in Varic' if shown else '')
        self.assertNotIn('GH-12', requested_line('Fixes GH-12'))

    def test_nobody_named_leaves_the_description_as_it_was(self):
        args = (['T-1'], ['Add subtract'], 'feat/x')
        self.assertEqual(main._pr_naming(*args, requested_by=''), main._pr_naming(*args))


if __name__ == '__main__':
    unittest.main()
