"""The laptop is a box: on the desktop profile Varic reads a local project's own folder.

`box_rpc.call` with `BOX_RPC_TRANSPORT='inproc'` runs the REAL `host_agent.executor` in this
process against a real git checkout in a temp dir. Nothing is faked but the folder. Pinned:

  * a read, a search and the tree come from the working copy as it is NOW -- an edit that was
    never committed and a file git has never seen are both there;
  * no op changes the folder: `sync` (which would `checkout --force`) and anything else that
    is not a read is refused, and afterwards `git status`, HEAD and the edited file's bytes
    are what they were;
  * the executor's jail holds through this transport: `..`, an absolute path, a link pointing
    out of the repo and `.git/` are all refused;
  * a caller gets the same exceptions and the same log line as from a cloud box;
  * hosted still asks Redis, and never needs `host_agent` to be importable.

The repo lives under a temp dir with a throwaway HOME; its content is harmless.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_inproc
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_box_inproc
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings, tag

from .. import box_code, box_rpc, local_box
from ..box_transport import inproc
from ..extension import box_repo
from ..factories import mkproject
from ..models import WorkerHost, Workspace
from . import test_box_rpc as rpc

EDITED = 'PRICE_CAP = 9001  # edited, never committed'


def _git(cwd, *args):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    done = subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
    )
    return done.stdout.decode()


class _Laptop(TestCase):
    def setUp(self):
        cache.clear()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='laptop-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        home = Path(self.tmp, 'home')
        home.mkdir()
        env = patch.dict(os.environ, {'HOME': str(home)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = Path(self.tmp, 'repo')
        (self.repo / 'app').mkdir(parents=True)
        self.pricing = self.repo / 'app' / 'pricing.py'
        self.pricing.write_text('PRICE_CAP = 4217\n')
        Path(self.tmp, 'outside.txt').write_text('NOT PART OF THE PROJECT\n')
        os.symlink('../outside.txt', self.repo / 'link.txt')
        _git(self.repo, 'init', '-q', '-b', 'main')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'first')
        self.pricing.write_text(EDITED + '\n')
        (self.repo / 'app' / 'draft.py').write_text('DRAFT_ONLY = True\n')

        self.user = User.objects.create_user('laptop', 'laptop@example.com', 'pw')
        self.project = mkproject(name='Mine', owner=self.user, execution_mode='local')
        self.box = local_box.attach(self.project, str(self.repo))

    def state(self):
        return (
            _git(self.repo, 'status', '--porcelain'),
            _git(self.repo, 'rev-parse', 'HEAD'),
            self.pricing.read_bytes(),
        )

    def call(self, op, timeout=8.0, **args):
        return box_rpc.call(self.box, op, {'project_id': self.project.id, **args}, timeout)

    def code(self, op, **args):
        reply = self.call(op, **args)
        self.assertFalse(reply['ok'], reply)
        return reply['error']['code']


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class ReadsTheWorkingCopy(_Laptop):
    def test_a_read_returns_the_uncommitted_edit(self):
        self.assertIn(EDITED, self.call('read', path='app/pricing.py')['data']['text'])

    def test_a_search_finds_the_uncommitted_edit_and_a_file_git_never_saw(self):
        self.assertIn('app/pricing.py', self.call('grep', pattern='9001')['data']['text'])
        self.assertIn('app/draft.py', self.call('grep', pattern='DRAFT_ONLY')['data']['text'])

    def test_the_tree_lists_a_file_git_never_saw(self):
        self.assertIn('draft.py', self.call('tree')['data']['text'])

    def test_chat_reads_through_the_same_reader_a_cloud_box_gets(self):
        reader = box_code.reader_for(self.project)
        self.assertIsInstance(reader, box_code.BoxCodeReader)
        self.assertIn(EDITED, reader.read('app/pricing.py'))
        self.assertIn('app/pricing.py', reader.grep('9001'))
        self.assertIn('pricing.py', reader.tree())
        reader.prefetch(
            [
                ('read_file', {'path': 'app/pricing.py'}),
                ('read_file', {'path': 'app/draft.py'}),
            ]
        )
        with patch.object(box_rpc, 'call') as call:
            self.assertIn(EDITED, reader.read('app/pricing.py'))
            self.assertIn('DRAFT_ONLY', reader.read('app/draft.py'))
        call.assert_not_called()

    def test_the_committed_version_is_still_reachable_by_git(self):
        self.assertIn(
            '4217', self.call('git_show', rev='HEAD', path='app/pricing.py')['data']['text']
        )
        self.assertEqual(
            self.call('head')['data']['sha'], _git(self.repo, 'rev-parse', 'HEAD').strip()
        )
        self.assertIn('first', self.call('git_log')['data']['text'])
        self.assertIn(
            '4217', self.call('git_blame', path='app/pricing.py', start=1, end=1)['data']['text']
        )

    def test_reading_changes_nothing(self):
        before = self.state()
        for op, args in (
            ('read', {'path': 'app/pricing.py'}),
            ('grep', {'pattern': 'PRICE'}),
            ('tree', {}),
            ('list_dir', {'path': 'app'}),
            ('exists', {'path': 'app/draft.py'}),
            ('head', {}),
            ('git_log', {}),
            ('git_show', {'rev': 'HEAD', 'path': 'app/pricing.py'}),
            ('git_diff_stat', {'a': 'HEAD', 'b': 'HEAD'}),
            ('git_changes', {'base': 'main', 'head': 'main'}),
            ('git_changes', {'base': 'main', 'head': 'main', 'path': 'app/pricing.py'}),
            ('git_blame', {'path': 'app/pricing.py', 'start': 1, 'end': 1}),
        ):
            self.assertTrue(self.call(op, **args)['ok'], op)
        self.assertEqual(self.state(), before)

    def test_the_box_is_online_without_a_redis_to_ask(self):
        with patch.object(box_rpc, '_redis', side_effect=AssertionError('no redis here')):
            self.assertTrue(box_rpc.is_online(self.box))
            self.assertTrue(box_code.online(self.box))

    def test_a_server_box_is_not_online_here_and_answers_nothing(self):
        # No channel reaches a server from this process; "online" would queue work onto it.
        server = WorkerHost.objects.create(workspace_id=self.box.workspace_id, name='web-03')
        self.assertFalse(box_code.online(server))
        with self.assertRaises(box_rpc.BoxOffline):
            box_rpc.call(server, 'read', {'project_id': self.project.id, 'path': 'app/pricing.py'})


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class NeverChangesTheFolder(_Laptop):
    def refused(self, op, **args):
        before = self.state()
        self.assertEqual(self.code(op, **args), 'refused')
        self.assertEqual(self.state(), before)

    def test_sync_is_refused_and_the_uncommitted_edit_survives(self):
        self.refused('sync', ref='main')

    def test_a_sync_hidden_in_a_batch_is_refused(self):
        self.refused(
            'batch',
            items=[
                {'op': 'read', 'args': {'path': 'app/pricing.py'}},
                {'op': 'sync', 'args': {'ref': 'main'}},
            ],
        )

    def test_a_batch_inside_a_batch_and_a_malformed_batch_are_refused(self):
        self.refused('batch', items=[{'op': 'batch', 'args': {'items': []}}])
        self.refused('batch', items={'op': 'sync'})
        self.refused('batch', items=['sync'])

    def test_an_op_nobody_has_called_read_only_is_refused(self):
        for op in ('write', 'checkout', 'git_fetch', '', None):
            self.refused(op, path='app/pricing.py', ref='main')

    def test_an_op_that_is_not_even_a_string_is_refused_the_same_way(self):
        for op in (['sync'], {'op': 'sync'}, 5, True, ('read',)):
            self.refused(op, ref='main')
            self.refused('batch', items=[{'op': op, 'args': {'ref': 'main'}}])

    def test_every_op_the_agent_announces_is_a_read_or_is_refused(self):
        from host_agent import executor

        self.assertEqual(set(executor.OPS) - inproc.READ_OPS, {'sync', 'batch'})
        self.assertLessEqual(inproc.READ_OPS, set(executor.OPS))

    def test_a_build_asking_for_a_checkout_fails_with_a_sentence(self):
        class Unavailable(Exception):
            pass

        before = self.state()
        with self.assertRaises(Unavailable) as caught:
            box_repo.checkout(self.project, 'main', Unavailable)
        self.assertIn('never changes it', str(caught.exception))
        self.assertEqual(self.state(), before)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class TheJailHolds(_Laptop):
    def test_a_path_climbing_out_is_refused(self):
        self.assertEqual(self.code('read', path='../outside.txt'), 'jail')
        self.assertEqual(self.code('read', path='app/../../outside.txt'), 'jail')

    def test_an_absolute_path_is_refused(self):
        self.assertEqual(self.code('read', path=os.path.join(self.tmp, 'outside.txt')), 'jail')

    def test_a_link_pointing_out_of_the_repo_is_refused(self):
        self.assertEqual(self.code('read', path='link.txt'), 'jail')
        self.assertEqual(self.code('exists', path='link.txt'), 'jail')

    def test_the_git_folder_is_not_readable(self):
        self.assertEqual(self.code('read', path='.git/config'), 'jail')

    def test_a_refusal_reaches_the_model_as_a_sentence_and_names_no_content(self):
        text = box_code.reader_for(self.project).read('../outside.txt')
        self.assertTrue(text.startswith('[error] '), text)
        self.assertNotIn('NOT PART OF THE PROJECT', text)

    def test_another_project_on_this_computer_is_not_answered(self):
        other = mkproject(name='Other', owner=self.user, execution_mode='local')
        reply = box_rpc.call(self.box, 'read', {'project_id': other.id, 'path': 'app/pricing.py'})
        self.assertEqual(reply['error']['code'], 'unassigned')


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class SameAnswersAsACloudBox(_Laptop):
    def test_a_call_logs_op_box_project_ms_and_outcome(self):
        with self.assertLogs('varic.box_rpc', level='INFO') as logs:
            self.call('read', path='app/pricing.py')
            self.call('read', path='../outside.txt')
            self.call('sync', ref='main')
        prefix = f'box={self.box.id} project={self.project.id} ms='
        self.assertRegex(logs.output[0], rf'op=read {prefix}\d+ outcome=ok$')
        self.assertRegex(logs.output[1], rf'op=read {prefix}\d+ outcome=jail$')
        self.assertRegex(logs.output[2], rf'op=sync {prefix}\d+ outcome=refused$')

    def test_a_switched_off_box_is_offline(self):
        WorkerHost.objects.filter(pk=self.box.pk).update(enabled=False)
        with self.assertLogs('varic.box_rpc', level='INFO') as logs:
            with self.assertRaises(box_rpc.BoxOffline):
                self.call('read', path='app/pricing.py')
        self.assertIn('outcome=offline', logs.output[0])
        self.project.refresh_from_db()
        self.assertTrue(box_code.reader_for(self.project).offline)

    def test_the_ninth_question_at_once_is_busy_not_a_hang(self):
        for _ in range(inproc.CAP):
            self.assertTrue(inproc._slots.acquire(blocking=False))
        try:
            with self.assertRaises(box_rpc.BoxBusy):
                self.call('read', path='app/pricing.py')
        finally:
            for _ in range(inproc.CAP):
                inproc._slots.release()
        self.assertTrue(self.call('read', path='app/pricing.py')['ok'])

    def test_an_op_past_its_deadline_answers_timeout_on_time(self):
        hang = threading.Event()
        self.addCleanup(hang.set)
        with patch('host_agent.executor._op', side_effect=lambda *a: hang.wait(5)):
            with self.assertLogs('varic.box_rpc', level='INFO') as logs:
                self.assertEqual(self.code('read', timeout=0.2, path='app/pricing.py'), 'timeout')
        self.assertIn('outcome=timeout', logs.output[0])
        ms = int(logs.output[0].split('ms=')[1].split()[0])
        self.assertLess(ms, 2000)

    def test_a_busy_or_offline_answer_is_the_same_exception_a_cloud_box_raises(self):
        for code, exc in (('busy', box_rpc.BoxBusy), ('offline', box_rpc.BoxOffline)):
            reply = {'ok': False, 'error': {'code': code, 'msg': 'said the box'}}
            with patch('host_agent.executor.execute', return_value=reply):
                with self.assertRaises(exc) as caught:
                    self.call('read', path='app/pricing.py')
            self.assertEqual(str(caught.exception), 'said the box')

    def test_a_folder_that_is_gone_is_an_answer_not_a_crash(self):
        shutil.rmtree(self.repo)
        self.assertEqual(self.code('read', path='app/pricing.py'), 'notfound')


@tag('desktop')
class TheLaptopBoxIsABoxInNameOnly(_Laptop):
    """What pointing a LOCAL project at "This computer" must NOT change."""

    def test_it_has_no_token_takes_no_work_and_is_not_the_default(self):
        self.assertIsNone(self.box.token_hash)
        self.assertEqual(self.box.work_kinds, [])
        self.assertIsNone(self.box.last_seen_at)
        ws = Workspace.objects.get(pk=self.project.workspace_id)
        self.assertIsNone(ws.default_box_id)
        self.assertEqual(ws.runs_on, Workspace.RunsOn.FLEET)

    def test_nothing_is_queued_for_it_and_no_job_reads_as_box_run(self):
        from .. import host_demand, host_work, llm_tokens
        from ..models import HostWork

        self.assertFalse(HostWork.objects.filter(project=self.project).exists())
        self.assertIsNone(llm_tokens.box_unit_for(self.project))
        self.assertFalse(host_work.live_host_exists(self.project, 'setup'))
        with override_settings(VARIC_BOX_EXECUTION=True):
            kinds = [HostWork.Kind.TICKETS, HostWork.Kind.RULEBOOK_SCAN]
            self.assertIsNone(host_demand.derive(self.box, kinds, 2))

    def test_a_second_project_shares_the_one_row(self):
        other = mkproject(name='Other', owner=self.user, execution_mode='local')
        self.assertEqual(local_box.attach(other, str(self.repo)).id, self.box.id)
        self.assertEqual(WorkerHost.objects.filter(name=local_box.NAME).count(), 1)


class HostedStillAsksRedis(TestCase):
    def test_an_unknown_transport_is_refused_by_name(self):
        with override_settings(BOX_RPC_TRANSPORT='carrier-pigeon'):
            with self.assertRaises(ImproperlyConfigured):
                box_rpc.is_online(1)

    def test_hosted_settings_name_the_redis_transport(self):
        if settings.SETTINGS_MODULE != 'config.settings':
            self.skipTest('the hosted settings module is not the one loaded')
        self.assertEqual(settings.BOX_RPC_TRANSPORT, 'redis')

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_call_travels_over_redis_with_host_agent_unimportable(self):
        """`None` in `sys.modules` makes `import host_agent` raise, as in the hosted image."""
        redis = rpc.FakeRedis()
        box_rpc._client = redis
        self.addCleanup(setattr, box_rpc, '_client', None)
        redis.set(box_rpc.LIVE.format(41), 'conn-1', ex=45)
        seen = {}

        def box():
            _key, raw = redis.blpop([box_rpc.REQ.format(41)], timeout=5)
            seen.update(json.loads(raw))
            reply = {'ok': True, 'data': {'text': 'from the wire'}}
            redis.rpush(box_rpc.RES.format(seen['id']), json.dumps(reply))

        blocked = {name: None for name in list(sys.modules) if name.split('.')[0] == 'host_agent'}
        blocked['host_agent'] = None
        with patch.dict(sys.modules, blocked):
            with self.assertRaises(ImportError):
                import host_agent  # noqa: F401
            thread = threading.Thread(target=box)
            thread.start()
            with patch.object(inproc, 'call', side_effect=AssertionError('not on hosted')):
                reply = box_rpc.call(41, 'read', {'project_id': 7, 'path': 'a.py'}, timeout=5)
            thread.join(5)
        self.assertEqual(reply['data']['text'], 'from the wire')
        self.assertEqual((seen['op'], seen['args']), ('read', {'project_id': 7, 'path': 'a.py'}))
        self.assertIn('deadline', seen)
