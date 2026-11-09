import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from agents_core.proc import Proc, base_env
from llm_core.harnesses.codex.env import codex_child_env

TOOL = 'import sys, time\nwhile True:\n    open(sys.argv[1], "a").write("x")\n    time.sleep(0.05)'
CLI = 'import subprocess, sys, time\nsubprocess.Popen([sys.executable, "-c", sys.argv[1], sys.argv[2]])\ntime.sleep(60)'


class ProcTests(unittest.TestCase):
    def test_stop_ends_the_commands_the_cli_started(self):
        out = os.path.join(tempfile.mkdtemp(), 'ticks')
        proc = Proc([sys.executable, '-c', CLI, TOOL, out], dict(os.environ), None)
        for _ in range(100):
            if os.path.exists(out):
                break
            time.sleep(0.05)
        proc.close()
        time.sleep(0.3)
        size = os.path.getsize(out)
        time.sleep(0.5)
        self.assertEqual(os.path.getsize(out), size)


class ChildEnvTests(unittest.TestCase):
    def test_the_box_keeps_its_otel_settings_from_the_agent_clis(self):
        with mock.patch.dict(os.environ, {'OTEL_EXPORTER_OTLP_HEADERS': 'x-api-key=k'}):
            for env in (base_env(), codex_child_env(os.environ, 'jail')):
                self.assertEqual([k for k in env if k.upper().startswith('OTEL_')], [])


if __name__ == '__main__':
    unittest.main()
