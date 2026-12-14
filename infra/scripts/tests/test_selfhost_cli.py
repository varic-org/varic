"""The `varic` CLI an operator types on a self-hosted server (infra/selfhost/varic): its help,
`varic logs` at a terminal and in a pipe, and `varic admin-reset` asking for the new password.

Hermetic: the CLI runs from a copy of itself over the real selfhost scripts; docker and id are
stubs on PATH, and a terminal is a pty this test holds the other end of.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_cli.py
"""

import os
import pty
import re
import select
import shutil
import signal
import subprocess
import tempfile
import termios
import time
import unittest

from selfhost_harness import ROOT

# The backend's answers: a password under 10 characters is refused the way bootstrap_admin
# refuses one (exit 3); what arrived on stdin is kept apart from the argv log.
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >>"$STUB_LOG"
case "$*" in
  *--password-stdin*)
    IFS= read -r pw
    printf '%s\n' "$pw" >>"$STUB_LOG.stdin"
    if [ "${#pw}" -lt 10 ]; then
      echo 'CommandError: This password is too short. It must contain at least 10 characters.' >&2
      exit 3
    fi
    [ -z "${BACKEND_DOWN:-}" ] || { echo 'no such service: backend' >&2; exit 1; }
    echo 'ops@example.com already exists (id=1); admin ensured, password reset.' ;;
  *--reset-password*) printf 'password: GENERATED-ONCE\nStore it now; it is not shown again.\n' ;;
esac
"""

GOOD = 'correct horse battery 42'
LOGS = 'compose --env-file .env.prod -f docker-compose.prod.yml logs '
# Dispatcher labels an operator is never told about: internals, the old alias, help itself.
HIDDEN = {'box', 'help', '-h', '--help', '*'}


def dispatched(cli):
    """The public commands the script answers to: the labels of its `case "$cmd"` blocks."""
    with open(cli) as fh:
        labels = re.findall(r'(?m)^  ([a-z_*|-]+)\)', fh.read())
    words = {w for label in labels for w in label.split('|')}
    return {w for w in words if w not in HIDDEN and not w.startswith('_')}


def echoes(fd):
    return bool(termios.tcgetattr(fd)[3] & termios.ECHO)


def ctrl_c(p, master):
    for _ in range(100):  # the prompt is up; wait until typing is really hidden
        if not echoes(master):
            break
        time.sleep(0.02)
    assert not echoes(master), 'the prompt hides what is typed'
    # A signal landing between bash printing the prompt and blocking in read(2) is held until
    # input arrives (bash defers a trapped INT there), so press again while it is still running,
    # as a person would. No person can land in that microsecond window; this test could.
    for _ in range(25):
        p.send_signal(signal.SIGINT)
        try:
            p.wait(timeout=0.2)
            return
        except subprocess.TimeoutExpired:
            pass


def ctrl_d(p, master):
    os.write(master, b'\x04')


class Cli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        for d in ('scripts/selfhost', 'selfhost'):
            shutil.copytree(
                os.path.join(ROOT, 'infra', d), os.path.join(self.dir, 'repo', 'infra', d)
            )
        self.cli = os.path.join(self.dir, 'repo', 'infra', 'selfhost', 'varic')
        self.log = os.path.join(self.dir, 'calls.log')
        open(self.log, 'w').close()
        os.mkdir(os.path.join(self.dir, 'bin'))
        for name, body in {'docker': DOCKER, 'id': '#!/bin/sh\necho 0\n'}.items():
            path = os.path.join(self.dir, 'bin', name)
            with open(path, 'w') as fh:
                fh.write(body)
            os.chmod(path, 0o755)

    def env(self, **extra):
        return {
            'PATH': f'{self.dir}/bin:/usr/bin:/bin',
            'HOME': self.dir,
            'STUB_LOG': self.log,
            'VARIC_ROOT': os.path.join(self.dir, 'root'),
            **extra,
        }

    def varic(self, *args, **env):
        return subprocess.run(
            ['bash', self.cli, *args],
            env=self.env(**env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def at_a_terminal(self, *args, answers=(), stdout_piped=False, **env):
        """Run with stdin, stdout and stderr on a terminal, typing each answer only once its
        prompt is on screen (a callable answer does its own typing). Returns (exit code,
        everything the terminal showed); self.echo is whether the terminal echoes afterwards.
        stdout_piped: stdout is a pipe instead, as in `PW=$(varic ...)`; it lands in self.piped."""
        master, slave = pty.openpty()
        p = subprocess.Popen(
            ['bash', self.cli, *args],
            env=self.env(**env),
            stdin=slave,
            stdout=subprocess.PIPE if stdout_piped else slave,
            stderr=slave,
        )
        os.close(slave)
        screen, typed = b'', 0
        answers = list(answers)
        while True:
            if not select.select([master], [], [], 20)[0]:
                p.kill()
                self.fail(f'hung; the terminal showed: {screen!r}')
            try:
                chunk = os.read(master, 4096)
            except OSError:  # Linux: the child closed its end
                break
            if not chunk:
                break
            screen += chunk
            if answers and answers[0][0].encode() in screen[typed:]:
                typed = len(screen)
                answer = answers.pop(0)[1]
                if callable(answer):
                    answer(p, master)
                else:
                    os.write(master, answer.encode() + b'\n')
        self.piped = ''
        if stdout_piped:
            self.piped = p.stdout.read().decode()
            p.stdout.close()
        rc = p.wait(timeout=20)
        self.echo = echoes(master)
        os.close(master)
        self.assertEqual(answers, [], f'never asked; the terminal showed: {screen!r}')
        return rc, screen.decode()

    def calls(self):
        with open(self.log) as fh:
            return fh.read().splitlines()

    def received(self):
        with open(self.log + '.stdin') as fh:
            return fh.read().splitlines()

    # ── help ──
    def test_help_lists_every_command_with_what_it_does(self):
        for word in ('help', '-h', '--help'):
            r = self.varic(word)
            self.assertEqual((r.returncode, r.stderr), (0, ''), word)
            listed = re.findall(r'(?m)^  varic (\S+)(.*)$', r.stdout)
            self.assertEqual(
                {cmd for cmd, _ in listed} - {'help'},
                dispatched(self.cli),
                'the help lists exactly the commands the script answers to',
            )
            for cmd, rest in listed:
                self.assertRegex(rest, r'\s{2,}\S', f'`varic {cmd}` has no description')
            self.assertIn('varic help ', r.stdout)
            self.assertIn('varic update --version X ', r.stdout)
            self.assertIn('varic set-domain --domain D --email E [--skip-dns-check] ', r.stdout)
            for leak in ('set -euo', 'box', '_setup', '_apply', '_ensure', '#'):
                self.assertNotIn(leak, r.stdout)

    def test_an_unknown_command_gets_the_help_as_an_error(self):
        for args in (('nope',), ()):
            r = self.varic(*args)
            self.assertEqual((r.returncode, r.stdout), (1, ''))
            self.assertIn('varic admin-reset EMAIL', r.stderr)

    # ── logs ──
    def test_logs_in_a_pipe_end_and_cover_the_last_day(self):
        r = self.varic('logs', 'backend')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), [LOGS + '--since 24h backend'])

    def test_logs_in_a_pipe_follow_when_asked(self):
        for flag in ('-f', '--follow'):
            open(self.log, 'w').close()
            self.assertEqual(self.varic('logs', flag, 'backend').returncode, 0)
            self.assertEqual(self.calls(), [LOGS + '-f --tail=200 backend'])

    def test_logs_at_a_terminal_follow(self):
        rc, _ = self.at_a_terminal('logs', 'backend')
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls(), [LOGS + '-f --tail=200 backend'])

    # ── admin-reset ──
    def test_admin_reset_at_a_terminal_asks_twice_and_never_shows_the_password(self):
        rc, screen = self.at_a_terminal(
            'admin-reset',
            'ops@example.com',
            answers=[('New password', GOOD), ('Again', GOOD)],
        )
        self.assertEqual(rc, 0, screen)
        self.assertEqual(self.received(), [GOOD], 'the backend got it on stdin')
        self.assertIn('password reset', screen)
        self.assertNotIn(GOOD, screen, 'not echoed, not printed')
        self.assertNotIn(GOOD, '\n'.join(self.calls()), 'not in any command line')
        self.assertNotIn('GENERATED-ONCE', screen)
        self.assertIn('--email ops@example.com --reset-password --password-stdin', self.calls()[0])

    def test_admin_reset_asks_again_when_the_two_differ(self):
        rc, screen = self.at_a_terminal(
            'admin-reset',
            'ops@example.com',
            answers=[
                ('New password', GOOD),
                ('Again', 'a slip of the finger'),
                ('New password', GOOD),
                ('Again', GOOD),
            ],
        )
        self.assertEqual(rc, 0, screen)
        self.assertIn('did not match', screen)
        self.assertEqual(self.received(), [GOOD], 'a mismatch never reaches the backend')

    def test_admin_reset_shows_why_a_password_was_refused_and_asks_again(self):
        rc, screen = self.at_a_terminal(
            'admin-reset',
            'ops@example.com',
            answers=[
                ('New password', 'short'),
                ('Again', 'short'),
                ('New password', GOOD),
                ('Again', GOOD),
            ],
        )
        self.assertEqual(rc, 0, screen)
        self.assertIn('This password is too short', screen)
        self.assertEqual(self.received(), ['short', GOOD])

    def test_admin_reset_stops_on_a_failure_that_is_not_the_password(self):
        rc, screen = self.at_a_terminal(
            'admin-reset',
            'ops@example.com',
            answers=[('New password', GOOD), ('Again', GOOD)],
            BACKEND_DOWN='1',
        )
        self.assertEqual(rc, 1, screen)
        self.assertIn('no such service', screen)

    def test_ctrl_c_at_either_password_prompt_leaves_the_terminal_echoing(self):
        for answers in (
            [('New password', ctrl_c)],
            [('New password', GOOD), ('Again', ctrl_c)],
        ):
            rc, screen = self.at_a_terminal('admin-reset', 'ops@example.com', answers=answers)
            self.assertEqual(rc, 130, screen)
            self.assertTrue(self.echo, 'typing shows again after the interrupt')
            self.assertFalse(os.path.exists(self.log + '.stdin'), 'nothing reached the backend')

    def test_ctrl_d_at_the_password_prompt_says_it_was_cancelled(self):
        for answers in (
            [('New password', ctrl_d)],
            [('New password', GOOD), ('Again', ctrl_d)],
        ):
            rc, screen = self.at_a_terminal('admin-reset', 'ops@example.com', answers=answers)
            self.assertEqual(rc, 1, screen)
            self.assertRegex(screen, r': \r*\n[^\n]*cancelled: the password is unchanged')
            self.assertTrue(self.echo)
            self.assertFalse(os.path.exists(self.log + '.stdin'), 'nothing reached the backend')

    def test_admin_reset_whose_output_is_captured_prints_a_generated_password_to_capture(self):
        rc, screen = self.at_a_terminal('admin-reset', 'ops@example.com', stdout_piped=True)
        self.assertEqual(rc, 0, screen)
        self.assertIn('password: GENERATED-ONCE', self.piped)
        self.assertNotIn('New password', screen)
        self.assertTrue(self.calls()[0].endswith('--email ops@example.com --reset-password'))

    def test_admin_reset_without_a_terminal_prints_a_generated_password(self):
        r = self.varic('admin-reset', 'ops@example.com')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('password: GENERATED-ONCE', r.stdout)
        self.assertTrue(self.calls()[0].endswith('--email ops@example.com --reset-password'))


if __name__ == '__main__':
    unittest.main()
