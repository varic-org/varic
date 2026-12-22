"""A chat that asks before every change: an edit and a command that does more than look ask; one "always" allows every edit, or a kind of command."""

import threading
import unittest

from agents_core import gate, rules


def run(command):
    return 'bash', {'command': command}


class AsksTests(unittest.TestCase):
    def test_a_read_and_a_command_that_only_looks_run_unasked(self):
        for tool, args in (
            ('Read', {'file_path': 'a.py'}),
            run('ls -la && git status'),
            run('cat a 2>/dev/null | grep x'),
            run('git -C sub log --oneline | head -3'),
            run('git worktree list'),
            run('find . -name "*.py" > /dev/null 2>&1'),
        ):
            self.assertEqual(rules.asks([], tool, args), ('', []), args)

    def test_a_looking_program_that_writes_or_runs_another_asks_this_once(self):
        for command in (
            'echo hi>out.txt', 'ls -la>f', 'echo x >&out.txt', 'echo hi>>out', 'ls &> out',
            'env -u ls rm -rf src', 'PATH=./x:$PATH ls', 'GIT_EXTERNAL_DIFF="touch p" git diff',
            "git -c core.fsmonitor='rm -rf src' status", 'git diff --output=a.py', 'git grep -Osh x',
            'sort -o a.py /dev/null', 'sort --compress-program=./x.sh big', 'uniq a a.py',
            'xxd -r hex a.py', 'tree -o out', 'find . -fprint0 out', 'rg --pre ./x.sh foo',
        ):  # fmt: skip
            self.assertEqual(rules.asks([], *run(command)), (rules.RUNS, []), command)

    def test_an_allowed_kind_does_not_cover_writing_its_output_into_a_file(self):
        allowed = rules.allows(['npm test'])
        self.assertEqual(rules.asks(allowed, *run('npm test -- x 2>&1')), ('', []))
        self.assertEqual(rules.asks(allowed, *run('npm test > src/app.py')), (rules.RUNS, []))

    def test_a_program_that_runs_what_it_is_handed_is_a_kind_only_with_its_file_or_module(self):
        for command, kinds in (
            ("python3 -c 'import os'", []), ('python3 x.py --fast', ['python3 x.py']),
            ('python -m pytest x', ['python -m pytest']), ('node -e 1', []), ('dash x.sh', []),
            ('cp a b', []), ('tee f', []),
        ):  # fmt: skip
            self.assertEqual(rules.asks([], *run(command)), (rules.RUNS, kinds), command)

    def test_typing_into_a_running_command_asks(self):
        self.assertEqual(rules.asks([], 'write_stdin', {'chars': 'rm x\n'}), (rules.RUNS, []))

    def test_an_edit_asks_until_edits_are_allowed(self):
        for tool in ('Edit', 'Write', 'write', 'edit'):
            asked = rules.asks([], tool, {'file_path': 'a.py'})
            self.assertEqual(asked, (rules.EDITS, ['edit']), tool)
        allowed = rules.allows(['edit'])
        self.assertEqual(rules.asks(allowed, 'Edit', {'file_path': 'b/c.py'}), ('', []))

    def test_a_command_asks_and_names_the_kind_one_always_allows(self):
        for command, kinds in (
            ('cd x && FOO=1 npm run test -- a', ['npm run']),
            ('python3 -m unittest discover -s tests 2>&1 | tail -4', ['python3 -m unittest']),
            ('sh -c "pytest -q"', ['pytest']),
            ('ruff check . && ruff format .', ['ruff']),
            ('./scripts/build.sh --fast', ['./scripts/build.sh']),
        ):
            self.assertEqual(rules.asks([], *run(command)), (rules.RUNS, kinds), command)

    def test_a_risky_program_or_a_looking_one_that_writes_is_only_ever_allowed_this_once(self):
        for command in (
            'rm a.txt',
            'echo hi > f.txt',
            'find . -name x -delete',
            'curl https://example.com/x',
            'git -C /x commit -m hi',
            'npm run build && rm -r dist',
        ):
            self.assertEqual(rules.asks([], *run(command)), (rules.RUNS, []), command)

    def test_an_allowed_kind_runs_unasked_with_whatever_follows_it_and_nothing_else(self):
        allowed = rules.allows(['npm run', 'pytest'])
        for command in ('npm run test -- a', 'npm run', 'cd x && pytest -q | tail -2'):
            self.assertEqual(rules.asks(allowed, *run(command)), ('', []), command)
        for command in ('npm install left-pad', 'npm runx', 'pytest -q && rm a'):
            self.assertEqual(rules.asks(allowed, *run(command))[0], rules.RUNS, command)

    def test_a_kind_is_saved_as_itself_however_it_is_spelled(self):
        saved = rules.allows(['./a[1].sh'])
        self.assertEqual(rules.asks(saved, *run('./a[1].sh x')), ('', []))
        self.assertEqual(rules.asks(saved, *run('./a1.sh x'))[0], rules.RUNS)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.steps = []
        self.gate = gate.Gate([], lambda *s: self.steps.append(s))
        self.addCleanup(self.gate.close)

    def ask(self, tool, args, answer=None):
        """The gate's verdict; `answer` (allow | deny, always) is the person's, given to the card."""
        out = {}
        t = threading.Thread(
            target=lambda: out.update(self.gate.ask({'tool': tool, 'input': args}))
        )
        t.start()
        if answer:
            for _ in range(200):
                if self.gate.pending:
                    break
                threading.Event().wait(0.01)
            aid = next(iter(self.gate.pending))
            if answer[1]:
                self.gate.rules = [*self.gate.always(aid, answer[0]), *self.gate.rules]
            self.gate.resolve(aid, answer[0], answer[1])
        t.join(5)
        return out

    def cards(self):
        return [s[2] for s in self.steps if s[0] == 'approval']

    def test_a_chat_that_does_not_ask_each_time_runs_an_edit_unasked(self):
        self.assertEqual(self.ask('Edit', {'file_path': 'a.py'}), {'decision': 'allow'})
        self.assertEqual(self.cards(), [])

    def test_always_on_an_edit_allows_every_edit_and_on_a_command_its_kind(self):
        self.gate.each = True
        said = self.ask('Edit', {'file_path': 'a.py'}, ('allow', True))
        self.assertEqual(said, {'decision': 'allow'})
        self.assertEqual(
            (self.cards()[0]['why'], self.cards()[0]['kinds']), (rules.EDITS, ['edit'])
        )
        self.assertEqual(self.ask('Write', {'file_path': 'b.py'}), {'decision': 'allow'})
        self.ask(*run('pytest -q'), ('allow', True))
        self.assertEqual(self.cards()[1]['kinds'], ['pytest'])
        self.assertEqual(self.ask(*run('pytest tests/a.py -k x')), {'decision': 'allow'})
        self.assertEqual(len(self.cards()), 2)

    def test_allow_once_asks_again_and_a_no_is_a_no(self):
        self.gate.each = True
        self.ask(*run('make build'), ('allow', False))
        self.assertEqual(self.ask(*run('make build'), ('deny', False))['decision'], 'deny')
        self.assertEqual(len(self.cards()), 2)

    def test_allow_all_never_asks_and_a_rule_that_asks_still_does(self):
        self.gate.each = True
        self.gate.allow_all = True
        self.assertEqual(self.ask(*run('make build')), {'decision': 'allow'})
        self.gate.allow_all = False
        self.ask(*run('git push origin main'), ('allow', False))
        self.assertEqual(self.cards()[0]['why'], 'publishes commits')
        self.assertNotIn('kinds', self.cards()[0])
