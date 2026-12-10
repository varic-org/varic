"""D4, asserted: the desktop keeps running setup NATIVELY, and needs no container runtime.

D4 is binding and it is the reason `setup_engine/` is permanent rather than transitional:
one engine, two machines. A box always containerises; a laptop never does. Converging them
was rejected because it would newly require every desktop user to install Docker to set up
their own local project.

That promise is easy to break by accident -- one module-level `container.detect()`, one
`require_enabled()` moved up a level, one import of the cage from the shell -- and none of
those would fail any other test in this package, because every other test here is about the
cage. So this file is the guard, and it asserts the promise four ways:

  * the engine IMPORTS with no docker and no podman anywhere on PATH;
  * `machine=None` builds a LocalMachine and never reaches the cage;
  * nothing in the native path shells out to a container runtime;
  * nothing in `setup_engine/` imports `orchestrator` -- the engine is the shared thing, so
    a reach back into the desktop would make it unusable from the box.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_native_path -v
"""

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from setup_engine import agent as setup_agent
from setup_engine import cage, container, local, shell
from setup_engine.conversation import STOPPED, Conversation
from setup_engine.home_harness import isolate_home

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NativePathNeedsNoRuntimeTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_the_engine_imports_with_no_container_runtime_on_path(self):
        """A fresh interpreter, an empty PATH, every engine module imported. A laptop with
        no Docker Desktop must be able to open the app, and this is the only test that
        would notice a module-level probe."""
        env = dict(os.environ, PATH='', PYTHONPATH=os.path.dirname(ENGINE))
        done = subprocess.run(
            [
                sys.executable,
                '-c',
                'import setup_engine.agent, setup_engine.shell, setup_engine.local, '
                'setup_engine.cage, setup_engine.container, setup_engine.llm',
            ],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_no_machine_means_a_local_machine_and_never_the_cage(self):
        with tempfile.TemporaryDirectory() as root:
            sh = shell.SetupShell(root)
        self.assertIsInstance(sh.machine, local.LocalMachine)
        self.assertNotIsInstance(sh.machine, cage.CageMachine)
        # `where` is what a refusal names, and it is the desktop's sentence, not the box's.
        self.assertEqual(sh.machine.where, 'this machine')
        # D5: a laptop is not disposable, so a machine-wide install still asks first.
        self.assertFalse(sh.machine.disposable)

    def test_a_native_capture_never_constructs_a_cage(self):
        """`Conversation(machine=None)` is the desktop journey. Anything that made the
        cage unconditional would trip `require_enabled()` here -- which is exactly the bug
        this guards, because on a laptop that flag is not set at all."""
        boom = AssertionError('the native path built a container')
        with (
            mock.patch.object(cage, 'CageMachine', side_effect=boom),
            mock.patch.object(container, 'detect', side_effect=boom),
            mock.patch.object(container, 'run_argv', side_effect=boom),
            mock.patch.object(setup_agent, 'setup_model', return_value='model-x'),
        ):
            import threading

            cancel = threading.Event()
            cancel.set()  # stops before the model turn: we are asserting the machine, not the run
            conv = Conversation('/tmp', machine=None, cancel=cancel)
            conv.run()
        self.assertEqual(conv.state, STOPPED)

    def test_the_runtime_pre_step_on_a_laptop_never_builds_a_container(self):
        """R743 on the native plane: the store is filled by mise run natively (D4), never by
        the box's fill container -- no fill argv, no image probe, no cage."""
        from setup_engine import runtime_fill
        from setup_engine.runtime_install import StoreConfig
        from setup_engine.tests import fake_mise

        boom = AssertionError('the native path built a container')

        class Opened(Exception):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, 'repo')
            os.makedirs(repo)
            with open(os.path.join(repo, '.nvmrc'), 'w') as fh:
                fh.write('18\n')
            fake_mise.fresh()
            mise, log = fake_mise.make(os.path.join(tmp, 'bin'), versions={'node': ['18.20.8']})
            store = os.path.join(tmp, 'store')
            cfg = StoreConfig(root=store, inner='', mise_bin=mise, plane='native')
            with (
                fake_mise.pinned(mise),
                mock.patch.object(cage, 'CageMachine', side_effect=boom),
                mock.patch.object(container, 'run_argv', side_effect=boom),
                mock.patch.object(runtime_fill, 'fill_argv', side_effect=boom),
                mock.patch.object(runtime_fill, 'probe_argv', side_effect=boom),
                mock.patch.object(setup_agent, 'setup_model', return_value='model-x'),
                mock.patch('setup_engine.conversation.open_session', side_effect=Opened),
                mock.patch('shutil.which', return_value=None),
            ):
                conv = Conversation(repo, machine=None, runtimes=cfg, autonomy='auto')
                with self.assertRaises(Opened):
                    conv.run()
            self.assertIsInstance(conv.shell.machine, local.LocalMachine)
            self.assertEqual(
                conv.prepared.record, {'node': {'version': '18.20.8', 'source': 'store'}}
            )
            self.assertEqual(conv.prepared.mounts, [])
            self.assertTrue(fake_mise.calls(log))

    def test_local_machine_runs_a_real_command_with_no_runtime(self):
        """The end of the promise: a command on the desktop is a subprocess, full stop."""
        with tempfile.TemporaryDirectory() as root:
            out = local.LocalMachine(root).run(
                [sys.executable, '-c', 'print("hi")'], cwd=root, timeout_s=60
            )
        self.assertEqual(out['exit_code'], 0)
        self.assertIn('hi', out['output'])


class EngineImportsNothingDesktopShapedTest(unittest.TestCase):
    """The engine has TWO callers. A reach back into `orchestrator` would make it unusable
    from the box, where that package is not installed -- and it would not fail anything
    here, because the desktop tests import the orchestrator anyway."""

    def setUp(self):
        isolate_home(self)

    def test_no_module_in_the_engine_imports_the_orchestrator(self):
        offenders = []
        for name in sorted(os.listdir(ENGINE)):
            if not name.endswith('.py'):
                continue
            with open(os.path.join(ENGINE, name), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [a.name.split('.')[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    roots = [(node.module or '').split('.')[0]]
                else:
                    continue
                if 'orchestrator' in roots or 'devtools' in roots or 'runner' in roots:
                    offenders.append(f'{name}:{node.lineno}')
        self.assertEqual(offenders, [], 'the shared engine imports a caller')


if __name__ == '__main__':
    unittest.main()
