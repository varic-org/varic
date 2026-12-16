"""MongoDB, hosted: the three read-only locks and the launch Varic builds (`hosted.mongodb`).

Run from services/:
    python -m unittest integrations.hosted.tests.test_mongodb -v

Hermetic: the probe is patched (`mongodb._run`); no Node, no database.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from integrations import hosted
from integrations.hosted import base, mongodb, runtime
from integrations.hosted.mongodb import judge, writes

READ = {
    'users': [{'user': 'ro', 'db': 'admin'}],
    'privileges': [
        {
            'resource': {'db': 'shop', 'collection': ''},
            'actions': [
                'changeStream',
                'collStats',
                'dbHash',
                'dbStats',
                'find',
                'killCursors',
                'listCollections',
                'listIndexes',
                'listSearchIndexes',
                'planCacheRead',
            ],
        }  # fmt: skip
    ],
    'listDatabases': 'ok',
}
READ_WRITE = {
    **READ,
    'privileges': [
        {
            'resource': {'db': 'shop', 'collection': ''},
            'actions': [
                *READ['privileges'][0]['actions'],
                'insert',
                'update',
                'remove',
                'dropCollection',
            ],
        }
    ],
}
SECRET = 'hunter2'
URI = f'mongodb://ro:{SECRET}@db.example:27017/shop'


class Vet(unittest.TestCase):
    def test_finds_a_write_stage_wherever_it_is(self):
        cases = {
            'top': {'pipeline': [{'$match': {}}, {'$out': 'x'}]},
            'merge': {'pipeline': [{'$merge': {'into': 'x'}}]},
            'facet': {'pipeline': [{'$facet': {'a': [{'$out': 'x'}]}}]},
            'lookup': {
                'pipeline': [
                    {'$lookup': {'from': 'c', 'pipeline': [{'$merge': {'into': 'x'}}], 'as': 'j'}}
                ]
            },
            'unionWith': {'pipeline': [{'$unionWith': {'coll': 'c', 'pipeline': [{'$out': 'x'}]}}]},
            'explain': {
                'method': [{'name': 'aggregate', 'arguments': {'pipeline': [{'$out': 'x'}]}}]
            },
            'string': {'pipeline': '[{"$out": "x"}]'},
        }
        for label, args in cases.items():
            with self.subTest(label=label):
                self.assertIn(writes(args), ('$out', '$merge'))

    def test_an_unreadable_pipeline_refuses(self):
        self.assertEqual(writes({'pipeline': '[{"$out"'}), mongodb.UNREADABLE)

    def test_a_read_is_not_a_write(self):
        self.assertEqual(
            writes({'filter': {'status': 'paid'}, 'pipeline': [{'$match': {'out': 1}}]}), ''
        )

    def test_who_refuses(self):
        args = {'pipeline': [{'$facet': {'a': [{'$out': 'x'}]}}]}
        self.assertIn('read-only MongoDB connection', mongodb.HOSTED.vet(args, True, False))
        self.assertIn('may only read', mongodb.HOSTED.vet(args, False, True))
        self.assertIsNone(mongodb.HOSTED.vet(args, False, False))  # a workflow step on read-write
        self.assertIsNone(mongodb.HOSTED.vet({'pipeline': []}, True, True))


class PrivilegeJudge(unittest.TestCase):
    def test_a_read_user_passes(self):
        self.assertEqual(judge(READ, True), ('', False))

    def test_a_read_write_user_is_refused_naming_actions_and_where(self):
        refusal, _ = judge(READ_WRITE, True)
        self.assertEqual(
            refusal,
            'This user can change data (insert, update, remove and 1 more on shop). '
            'Use a read-only user, or untick Read only.',
        )

    def test_any_action_and_unknown_actions_fail_closed(self):
        status = {
            **READ,
            'privileges': [{'resource': {'anyResource': True}, 'actions': ['anyAction']}],
        }
        self.assertIn('anyAction on everything', judge(status, True)[0])

    def test_writes_are_fine_when_read_only_is_unticked(self):
        self.assertEqual(judge(READ_WRITE, False), ('', False))

    def test_no_access_control_is_allowed_and_flagged(self):
        self.assertEqual(
            judge({'users': [], 'privileges': [], 'listDatabases': 'ok'}, True), ('', True)
        )

    def test_not_signed_in_is_refused(self):
        self.assertEqual(
            judge({'users': [], 'privileges': [], 'listDatabases': 13}, True)[0], mongodb.NEEDS_USER
        )


class _Installed:
    """A fake package dir and a 'node' that exists, set in the environment for one test."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        entry = root / 'node_modules' / 'mongodb-mcp-server' / 'dist' / 'index.js'
        entry.parent.mkdir(parents=True)
        entry.write_text('')
        self.env = mock.patch.dict(
            os.environ,
            {
                runtime.NODE_ENV: sys.executable,
                runtime.ELECTRON_ENV: '1',
                runtime.dir_env(mongodb.HOSTED): str(root),
            },
        )
        self.env.start()
        self.root = root
        return self

    def __exit__(self, *exc):
        self.env.stop()
        self.tmp.cleanup()


def _source(**kw):
    return {
        'name': 'orders',
        'hosted': 'mongodb',
        'connection_string': URI,
        'read_only': True,
        'private_ok': True,
        **kw,
    }


class Launching(unittest.TestCase):
    def start(self, status=READ, **kw):
        launch = hosted.launch_for(_source(**kw))
        with mock.patch.object(mongodb, '_run', return_value=status) as run:
            spec = launch.start()
        self.addCleanup(launch.close)
        return spec, run

    def test_the_secret_is_in_the_environment_only(self):
        with _Installed() as box:
            spec, run = self.start()
        self.assertEqual(spec.command, sys.executable)
        self.assertNotIn(SECRET, ' '.join([spec.command, *spec.args]))
        self.assertEqual(
            spec.args,
            ('--use-system-ca', str(box.root / 'node_modules/mongodb-mcp-server/dist/index.js'), '--transport', 'stdio',
             '--disabledTools', 'connect,disconnect,export,atlas-local,assistant', '--readOnly'),
        )  # fmt: skip
        self.assertEqual(
            set(spec.env),
            {
                'ELECTRON_RUN_AS_NODE',
                'MDB_MCP_CONNECTION_STRINGS',
                'MDB_MCP_TELEMETRY',
                'DO_NOT_TRACK',
                'MDB_MCP_LOGGERS',
            },
        )
        self.assertEqual(json.loads(spec.env['MDB_MCP_CONNECTION_STRINGS']), {'preconfigured': URI})
        self.assertEqual(
            (spec.env['MDB_MCP_TELEMETRY'], spec.env['MDB_MCP_LOGGERS']), ('disabled', 'stderr')
        )
        self.assertEqual(run.call_args.args[3:5], (str(runtime.PROBE), 'check'))  # lock 1, first
        self.assertEqual(run.call_args.args[2], box.root)  # NODE_PATH root: the hosted package

    def test_the_model_is_told_the_database_not_just_the_connection_name(self):
        for uri, said in (
            (URI, 'Its data is in database "shop" ("orders" is this connection\'s name'),
            (URI.rsplit('/', 1)[0], 'Call list-databases to find its databases ("orders"'),
        ):
            launch = hosted.launch_for(_source(connection_string=uri))
            self.addCleanup(launch.close)
            with _Installed(), mock.patch.object(mongodb, '_run', return_value=READ):
                launch.start()
            self.assertIn('Use connectionId "preconfigured"', launch.note)
            self.assertIn(said, launch.note)

    def test_read_write_has_no_read_only_flag(self):
        with _Installed():
            spec, _ = self.start(READ_WRITE, read_only=False)
        self.assertNotIn('--readOnly', spec.args)

    def test_a_write_capable_user_on_read_only_is_refused_at_spawn(self):
        with _Installed(), self.assertRaises(hosted.HostedRefused) as caught:
            self.start(READ_WRITE)
        self.assertIn('This user can change data', str(caught.exception))

    def test_cloud_goes_through_the_relay(self):
        with _Installed():
            spec, run = self.start(private_ok=False)
        sent = json.loads(spec.env['MDB_MCP_CONNECTION_STRINGS'])['preconfigured']
        self.assertIn('proxyHost=127.0.0.1&proxyPort=', sent)
        self.assertEqual(run.call_args.args[5], sent)  # the probe went the same way

    def test_not_installed_is_typed(self):
        with mock.patch.dict(
            os.environ,
            {runtime.NODE_ENV: sys.executable, runtime.dir_env(mongodb.HOSTED): '/nowhere'},
        ):
            with self.assertRaises(hosted.HostedNotInstalled):
                hosted.launch_for(_source()).start()

    def test_node_named_bare_is_found_on_path(self):
        # The cloud image sets VARIC_HOSTED_NODE=node, not a path: it must still be found.
        here = Path(sys.executable)
        env = {runtime.NODE_ENV: here.name, 'PATH': str(here.parent)}
        self.assertEqual(Path(runtime.node(mongodb.HOSTED, env)[0]), here)

    def test_node_missing_from_path_says_so(self):
        env = {runtime.NODE_ENV: 'no-such-node-binary', 'PATH': '/nowhere'}
        with self.assertRaises(hosted.HostedNotInstalled) as caught:
            runtime.node(mongodb.HOSTED, env)
        self.assertEqual(str(caught.exception), 'there is no Node here to run MongoDB with')

    def test_an_unknown_id_refuses_at_start_not_at_build(self):
        launch = hosted.launch_for(_source(hosted='sh'))
        with self.assertRaises(hosted.HostedRefused) as caught:
            launch.start()
        self.assertEqual(str(caught.exception), 'sh is not a server Varic runs')

    def test_the_cap_is_reported_and_freed(self):
        with _Installed():
            held = [hosted.launch_for(_source()) for _ in range(base.CAP)]
            with mock.patch.object(mongodb, '_run', return_value=READ):
                for launch in held:
                    launch.start()
                spare = hosted.launch_for(_source())
                with self.assertRaises(hosted.HostedRefused) as caught:
                    spare.start()
                self.assertEqual(
                    str(caught.exception),
                    f'MongoDB: Varic is already running {base.CAP} of these here — try again in a moment',
                )
                held[0].close()
                held[0].close()  # idempotent: frees one slot, once
                spare.start()
                spare.close()
            for launch in held[1:]:
                launch.close()

    def test_close_before_start_finishes_still_cleans_up(self):
        launch = hosted.launch_for(_source())
        launch.close()
        closed = []
        launch.on_close(lambda: closed.append(1))
        self.assertEqual(closed, [1])


class Budget(unittest.TestCase):
    """A spawn's checks fit inside the handshake, so their own sentence is what the run says."""

    def test_the_checks_fit_inside_the_handshake(self):
        from llm_core.sources.mcp_sdk import HANDSHAKE_SECONDS

        self.assertLess(mongodb.LAUNCH_CHECK_SECONDS, HANDSHAKE_SECONDS - 5)

    def test_srv_and_check_share_one_budget(self):
        clock = [100.0]
        timeouts = []

        def probe(*args):
            timeouts.append(args[6])
            clock[0] += 5  # each check takes 5 s
            if args[4] == 'srv':
                return {'srv': [{'name': 'a.db.example', 'port': 27017}], 'txt': []}
            return READ

        launch = hosted.launch_for(
            _source(connection_string='mongodb+srv://ro:pw@db.example/shop', private_ok=False)
        )
        self.addCleanup(launch.close)
        with (
            _Installed(),
            mock.patch.object(mongodb.time, 'monotonic', lambda: clock[0]),
            mock.patch.object(mongodb, '_run', side_effect=probe),
        ):
            launch.start()
        self.assertEqual(timeouts, [mongodb.LAUNCH_CHECK_SECONDS, mongodb.LAUNCH_CHECK_SECONDS - 5])

    def test_a_check_that_runs_out_says_so_and_is_killed_by_run(self):
        launch = hosted.launch_for(_source())
        self.addCleanup(launch.close)
        late = mongodb.subprocess.TimeoutExpired('node', mongodb.LAUNCH_CHECK_SECONDS)
        with (
            _Installed(),
            mock.patch.object(mongodb.subprocess, 'run', side_effect=late) as run,
            self.assertRaises(hosted.HostedRefused) as caught,
        ):
            launch.start()
        self.assertAlmostEqual(run.call_args.kwargs['timeout'], mongodb.LAUNCH_CHECK_SECONDS, 1)
        self.assertEqual(str(caught.exception), 'MongoDB could not be checked: no answer in 12 s')

    def test_the_save_check_keeps_its_full_time(self):
        done = mock.Mock(returncode=0, stdout=json.dumps(READ) + '\n', stderr='')
        with _Installed(), mock.patch.object(mongodb.subprocess, 'run', return_value=done) as run:
            mongodb.HOSTED.check(URI, True, True)
        self.assertEqual(run.call_args.kwargs['timeout'], mongodb.PROBE_SECONDS)


class Probe(unittest.TestCase):
    def test_the_probe_ships_in_this_package(self):
        self.assertEqual(runtime.PROBE, Path(runtime.__file__).resolve().parent / 'probe.mjs')
        self.assertTrue(runtime.PROBE.is_file())

    def test_it_runs_with_node_path_at_the_hosted_package(self):
        done = mock.Mock(returncode=0, stdout='{"users": []}\n', stderr='')
        with mock.patch.object(mongodb.subprocess, 'run', return_value=done) as run:
            mongodb._run(
                '/bin/node', {}, Path('/opt/varic/hosted/mongodb'), str(runtime.PROBE), 'check', URI
            )
        argv, env = run.call_args.args[0], run.call_args.kwargs['env']
        self.assertEqual(argv, ['/bin/node', '--use-system-ca', str(runtime.PROBE), 'check'])
        self.assertEqual(env['NODE_PATH'], '/opt/varic/hosted/mongodb/node_modules')
        self.assertEqual(env['MDB_URI'], URI)
        self.assertNotIn(SECRET, ' '.join(argv))

    def test_it_gets_the_same_base_environment_as_the_server(self):
        # Windows: a process without SystemRoot cannot open a socket.
        done = mock.Mock(returncode=0, stdout='{"users": []}\n', stderr='')
        base_env = {'SystemRoot': r'C:\Windows', 'PATH': '/usr/bin', 'TEMP': r'C:\Temp'}
        with (
            mock.patch('mcp.client.stdio.get_default_environment', return_value=base_env),
            mock.patch.object(mongodb.subprocess, 'run', return_value=done) as run,
        ):
            mongodb._run('/bin/node', {'ELECTRON_RUN_AS_NODE': '1'}, Path('/r'), 'p', 'check', URI)
        env = run.call_args.kwargs['env']
        self.assertEqual({k: env[k] for k in base_env}, base_env)
        self.assertEqual(env['ELECTRON_RUN_AS_NODE'], '1')
        self.assertEqual(env['MDB_URI'], URI)

    def test_the_base_environment_carries_system_root_and_path(self):
        from mcp.client import stdio

        with (
            mock.patch.object(stdio, 'DEFAULT_INHERITED_ENV_VARS', ['PATH', 'SYSTEMROOT', 'TEMP']),
            mock.patch.dict(os.environ, {'SYSTEMROOT': r'C:\Windows', 'PATH': '/x', 'TEMP': '/t'}),
        ):
            done = mock.Mock(returncode=0, stdout='{"users": []}\n', stderr='')
            with mock.patch.object(mongodb.subprocess, 'run', return_value=done) as run:
                mongodb._run('/bin/node', {}, Path('/r'), 'p', 'check', URI)
        env = run.call_args.kwargs['env']
        self.assertEqual((env['SYSTEMROOT'], env['PATH'], env['TEMP']), (r'C:\Windows', '/x', '/t'))


class Registry(unittest.TestCase):
    def test_mongodb_is_registered_by_its_file(self):
        self.assertEqual(hosted.hosted_ids(), ['mongodb'])
        self.assertIs(hosted.hosted_for('mongodb'), mongodb.HOSTED)

    def test_writes_for_a_door(self):
        args = {'pipeline': [{'$out': 'x'}]}
        self.assertIn('$out', hosted.writes({'hosted': 'mongodb'}, args))
        self.assertEqual(hosted.writes({'hosted': 'mongodb'}, {'filter': {}}), '')
        self.assertEqual(hosted.writes({'url': 'https://x'}, args), '')
