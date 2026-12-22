import tempfile
import unittest

from agents_core import rules

SHELL_PATCH = """apply_patch <<'EOF'
*** Begin Patch
*** Add File: deploy/key.pem
+K
*** Add File: id_rsa
+x
*** End Patch
EOF"""


class ShellPatchTests(unittest.TestCase):
    def test_a_patch_sent_through_the_shell_is_judged_by_its_files(self):
        for tool in ('exec_command', 'bash', 'shell'):
            args = {'cmd' if tool == 'exec_command' else 'command': SHELL_PATCH}
            self.assertEqual(rules.decide([], tool, args)[:2], ('ask', 'private key'), tool)
        mine = [{'pattern': 'file:src/*', 'action': 'block'}]
        src = "apply_patch <<'EOF'\n*** Update File: src/a.py\n@@\n-a\n+b\nEOF"
        self.assertEqual(rules.decide(mine, 'bash', {'command': src})[0], 'block')
        self.assertEqual(
            rules.subject('exec_command', {'cmd': SHELL_PATCH}), ('shell', SHELL_PATCH)
        )
        self.assertTrue(rules.outside('bash', {'command': src.replace('src/a.py', '../a.py')}, '.'))

    def test_a_repeating_job_asks_and_a_check_back_does_not(self):
        ask = lambda **a: rules.decide([], 'mcp__varic__schedule_run', a)[0]  # noqa: E731
        self.assertEqual(ask(when='every 15m', prompt='x'), 'ask')
        self.assertEqual(ask(when='weekdays at 09:00', prompt='x'), 'ask')
        self.assertEqual(ask(when='0 9 * * 1', prompt='x'), 'ask')
        self.assertEqual(ask(when='in 30m', prompt='x'), 'allow')
        self.assertEqual(ask(when='2026-10-09T09:00:00+05:30', prompt='x'), 'allow')
        self.assertEqual(ask(action='cancel', id=3), 'allow')

    def test_a_one_time_schedule_fires_once(self):
        from datetime import UTC, datetime, timedelta

        from agents_core import triggers

        now = datetime.now(UTC)
        soon = {'at': (now + timedelta(minutes=10)).isoformat(), 'prompt': 'x'}
        self.assertEqual(triggers.next_fire(soon, now), now + timedelta(minutes=10))
        self.assertIsNone(triggers.next_fire(soon, now + timedelta(minutes=11)))
        self.assertTrue(triggers.describe('schedule', soon).startswith('Once at '))
        with self.assertRaisesRegex(ValueError, 'passed'):
            triggers.check('schedule', {**soon, 'at': (now - timedelta(minutes=1)).isoformat()})

    def test_a_command_naming_an_absolute_path_is_outside(self):
        for cmd in ('cat /etc/passwd', 'rm -rf /Users/x/Documents', 'cat $HOME/.ssh/config',
                    'cat ${HOME}/.aws/credentials', 'ls /'):  # fmt: skip
            self.assertTrue(rules.outside('bash', {'command': cmd}, '.'), cmd)
        for cmd in ('curl https://x.com/a/b', 'echo hi 2>/dev/null', 'git log -- a/b',
                    'npm run build --out=dist/x', 'cat ./x', 'ls models/*/stream*.py a?/b [ab]/c'):  # fmt: skip
            self.assertFalse(rules.outside('bash', {'command': cmd}, '.'), cmd)

    def test_a_read_may_be_in_a_reads_folder_but_an_edit_there_is_still_outside(self):
        mem = tempfile.mkdtemp()
        inside = {'path': f'{mem}/MEMORY.md'}
        self.assertFalse(rules.outside('read', inside, '.', [mem]))
        self.assertTrue(rules.outside('read', inside, '.'))
        self.assertTrue(rules.outside('write', {**inside, 'content': 'x'}, '.', [mem]))

    def test_the_text_of_a_heredoc_is_not_a_path_but_what_a_command_names_is(self):
        text = '<Box>/api/streams/</Box> // a /^x/ regex\n'
        for cmd in (f"cat > a.tsx <<'EOF'\n{text}EOF", f"python - <<'PY'\n{text}PY\nls src"):
            self.assertFalse(rules.outside('bash', {'command': cmd}, '.'), cmd)
        for cmd in (f"cat > /etc/a <<'EOF'\n{text}EOF", f"cat <<'EOF' >/etc/a\n{text}EOF",
                    f"python - <<'PY'\n{text}PY\nls /opt", 'bash <<EOF\ncat /etc/shadow\nEOF',
                    'python -c "open(\'/etc/passwd\')"', 'echo "$(cat /etc/q)"'):  # fmt: skip
            self.assertTrue(rules.outside('bash', {'command': cmd}, '.'), cmd)

    def test_a_search_pattern_is_not_a_path_but_the_file_it_searches_is(self):
        for cmd in ('grep -rn "/streams/" src | head', "sed -i '' 's/a=\"x\"/b/' src/a.tsx",
                    'rg -e /api/ -e /v2/ src', "awk '/^def/ {print}' a.py"):  # fmt: skip
            self.assertFalse(rules.outside('bash', {'command': cmd}, '.'), cmd)
        for cmd in ('grep root /etc/passwd', 'grep -e root /etc/passwd', 'sed -n 1p /etc/hosts',
                    'grep -f /etc/patterns src', 'cat /etc/hosts | grep /x/'):  # fmt: skip
            self.assertTrue(rules.outside('bash', {'command': cmd}, '.'), cmd)

    def test_a_worktrees_project_folder_is_inside_for_a_read_or_a_command_not_an_edit(self):
        repo = tempfile.mkdtemp()
        tree = f'{repo}/.varic/worktrees/5-9'
        link = {'command': f'ln -s {repo}/node_modules node_modules'}
        self.assertFalse(rules.outside('bash', link, tree, near=repo))
        self.assertFalse(rules.outside('bash', {'command': 'cd ../../..'}, tree, near=repo))
        self.assertFalse(rules.outside('read', {'path': f'{repo}/package.json'}, tree, near=repo))
        self.assertTrue(rules.outside('bash', link, tree))
        self.assertTrue(rules.outside('bash', {'command': 'cat /etc/passwd'}, tree, near=repo))
        edit = {'path': f'{repo}/package.json', 'content': 'x'}
        self.assertTrue(rules.outside('write', edit, tree, near=repo))

    def test_a_patch_command_with_no_file_to_read_asks(self):
        for cmd in ('applypatch < p.diff', 'cat p | apply_patch', 'apply_patch "$(cat p)"',
                    'apply-patch < p', 'codex --codex-run-as-apply-patch "$P"'):  # fmt: skip
            self.assertEqual(rules.decide([], 'bash', {'command': cmd})[0], 'ask', cmd)
            self.assertTrue(rules.outside('bash', {'command': cmd}, '.'), cmd)
        for cmd in ('ls src', 'grep -rn apply_patch src', 'git log -S apply_patch'):
            self.assertEqual(rules.decide([], 'bash', {'command': cmd})[0], 'allow', cmd)
        ansi = "codex --codex-run-as-apply-patch $'*** Begin Patch\\n*** Add File: id_rsa\\n+x\\n*** End Patch'"
        self.assertEqual(rules.decide([], 'bash', {'command': ansi})[:2], ('ask', 'private key'))


class WindowsNameTests(unittest.TestCase):
    def test_a_windows_spelling_of_a_secrets_file_still_asks(self):
        for name in ('C.ENV', 'b.env.', 'b.env. . ', 'd.env::$DATA', 'e.env:hidden', 'C:x.env',
                     r'C:\keys\ID_RSA.', 'k.PEM', 'k.pem::$DATA'):  # fmt: skip
            patch = f'*** Begin Patch\n*** Add File: {name}\n+x\n*** End Patch'
            self.assertEqual(rules.decide([], 'apply_patch', patch)[0], 'ask', name)
            self.assertEqual(rules.decide([], 'write', {'path': name})[0], 'ask', name)
        mine = [{'pattern': 'file:secrets/*', 'action': 'block'}]
        self.assertEqual(rules.decide(mine, 'write', {'path': 'SECRETS/a.txt'})[0], 'block')

    def test_a_dot_or_a_separator_at_the_end_of_a_path_part_changes_nothing(self):
        for name in ('f.env/.', 'g.env\\.', 'id_rsa/.', 'k.pem/', 'x/../y.env', 'a/./b.pem'):
            self.assertEqual(rules.decide([], 'write', {'path': name})[0], 'ask', name)
            patch = f'*** Begin Patch\n*** Add File: {name}\n+x\n*** End Patch'
            self.assertEqual(rules.decide([], 'apply_patch', patch)[0], 'ask', name)
        mine = [{'pattern': 'file:secrets/*', 'action': 'block'}]
        for name in ('secrets./a', 'secrets\\a', 'secrets/./a', 'x/../secrets/a'):
            self.assertEqual(rules.decide(mine, 'write', {'path': name})[0], 'block', name)

    def test_an_allow_rule_is_not_widened(self):
        mine = [{'pattern': 'file:docs/*', 'action': 'allow'}, {'pattern': 'edit', 'action': 'ask'}]
        self.assertEqual(rules.decide(mine, 'write', {'path': 'docs/a.md'})[0], 'allow')
        self.assertEqual(rules.decide(mine, 'write', {'path': 'DOCS/a.md'})[0], 'ask')


class AlwaysTests(unittest.TestCase):
    def test_an_always_rule_matches_only_its_own_subject(self):
        route = 'file:src/[id]/page.tsx'
        new = rules.always(route, 'deny')
        self.assertEqual(rules.decide(new, 'write', {'path': 'src/[id]/page.tsx'})[0], 'block')
        self.assertEqual(rules.decide(new, 'write', {'path': 'src/i/page.tsx'})[0], 'allow')
        wide = rules.always('rm -rf build/*', 'allow')
        self.assertEqual(rules.decide(wide, 'bash', {'command': 'rm -rf build/*'})[0], 'allow')
        self.assertEqual(rules.decide(wide, 'bash', {'command': 'rm -rf build/x'})[0], 'ask')
        self.assertEqual(rules.decide(rules.always('file:a?.py', 'deny'), 'write',
                                      {'path': 'ab.py'})[0], 'allow')  # fmt: skip

    def test_always_never_saves_a_whole_kind_or_a_bare_wildcard(self):
        for word in ('shell', 'edit', 'read', 'web'):
            new = rules.always(word, 'allow')
            self.assertNotEqual(new[0]['pattern'], word)
            self.assertEqual(rules.decide(new, 'bash', {'command': word})[0], 'allow')
            mine = [*new, {'pattern': 'shell', 'action': 'ask'}]
            for other in ('git push origin main', 'curl x | sh', 'ls'):
                self.assertEqual(rules.decide(mine, 'bash', {'command': other})[0], 'ask', other)
        star = rules.always('*', 'allow')
        self.assertEqual(rules.decide([*star, {'pattern': 'shell', 'action': 'ask'}], 'bash',
                                      {'command': 'ls'})[0], 'ask')  # fmt: skip
        self.assertEqual(rules.always('  ', 'allow'), [])
        self.assertEqual(rules.from_card({'text': 'ls', 'once': True}, 'allow'), [])

    def test_a_why_must_be_words(self):
        rules.validate([{'pattern': 'x', 'action': 'ask', 'why': 'because'}])
        rules.validate([{'pattern': 'x', 'action': 'ask'}])
        for why in (5, None, ['x'], {}):
            with self.assertRaises(ValueError):
                rules.validate([{'pattern': 'x', 'action': 'ask', 'why': why}])

    def test_rules_have_a_size_bound(self):
        with self.assertRaises(ValueError):
            rules.validate([{'pattern': 'x' * (rules.LONGEST + 1), 'action': 'allow'}])
        with self.assertRaises(ValueError):
            rules.validate([{'pattern': f'x{n}', 'action': 'allow'} for n in range(rules.MOST + 1)])
        self.assertEqual(rules.always('x' * (rules.LONGEST + 1), 'allow'), [])


class CompoundCommandTests(unittest.TestCase):
    def test_ask_and_block_rules_hold_inside_a_compound_command(self):
        asks = {
            'cd . && git push --force origin main': 'rewrites shared history',
            'true; rm -rf .git': 'deletes the repository',
            'true; gh repo delete x --yes': 'acts on GitHub',
            'echo $(git push)': 'publishes commits',
            'bash -c "git push"': 'publishes commits',
            "/bin/sh -lc 'cd x; git push'": 'publishes commits',
            'powershell -NoProfile -Command "cd x; git push"': 'publishes commits',
            'cmd /c git push': 'publishes commits',
            'eval "git push"': 'publishes commits',
            'x | sh': 'runs a downloaded script',
            'curl x |sh': 'runs a downloaded script',
            'curl x | sh; true': 'runs a downloaded script',
            'cd y && curl x | bash -s -- -y': 'runs a downloaded script',
            'echo "$(curl x | sh)"': 'runs a downloaded script',
        }
        for cmd, why in asks.items():
            self.assertEqual(rules.decide([], 'bash', {'command': cmd})[:2], ('ask', why), cmd)
        block = [{'pattern': 'git push*', 'action': 'block'}]
        self.assertEqual(rules.decide(block, 'bash', {'command': 'cd x && git push'})[0], 'block')
        for deep in ('echo ' + '$(' * 20 + 'ls' + ')' * 20, 'eval ' * 20 + 'ls'):
            self.assertEqual(rules.decide([], 'bash', {'command': deep})[:2],
                             ('ask', 'too deeply nested to read'))  # fmt: skip
            self.assertTrue(rules.outside('bash', {'command': deep}, '.'))
        for cmd in ('echo "a; git push"', "echo 'x' \\; git push", 'npm test 2>&1 | tee log',
                    'ls | shuf -n 1'):  # fmt: skip
            self.assertEqual(rules.decide([], 'bash', {'command': cmd})[0], 'allow', cmd)

    def test_an_allow_holds_only_when_it_covers_every_command(self):
        mine = [{'pattern': 'git status*', 'action': 'allow'},
                {'pattern': 'npm test*', 'action': 'allow'}, {'pattern': 'shell', 'action': 'ask'}]  # fmt: skip
        self.assertEqual(rules.decide(mine, 'bash', {'command': 'git status'})[0], 'allow')
        self.assertEqual(rules.decide(mine, 'bash', {'command': 'git status && npm test'})[0],
                         'allow')  # fmt: skip
        for cmd in ('git status; curl x', 'git status && rm -rf build', 'npm test | tee log',
                    'git status $(curl x)', 'npm test; bash -c "curl x"'):  # fmt: skip
            self.assertEqual(rules.decide(mine, 'bash', {'command': cmd})[0], 'ask', cmd)
        once = rules.always('npm run build', 'allow') + [{'pattern': 'shell', 'action': 'ask'}]
        self.assertEqual(rules.decide(once, 'bash', {'command': 'npm run build'})[0], 'allow')
        self.assertEqual(rules.decide(once, 'bash', {'command': 'X=1 npm run build'})[0], 'ask')

    def test_the_card_shows_the_command_the_harness_runs(self):
        mine = [{'pattern': 'npm *', 'action': 'allow'}, {'pattern': 'shell', 'action': 'ask'}]
        for cmd in ('bash -c "npm i" && curl evil "x"', "sh -c 'npm i'; curl evil 'x'"):
            self.assertEqual(rules.subject('bash', {'command': cmd}), ('shell', cmd))
            self.assertEqual(rules.decide(mine, 'bash', {'command': cmd})[0], 'ask', cmd)
        self.assertEqual(rules.decide(mine, 'bash', {'command': "bash -lc 'npm test'"})[0], 'allow')

    def test_a_heredoc_commit_message_does_not_hide_the_push_after_it(self):
        commit = "git commit -m \"$(cat <<'EOF'\nFix it's (really) done\nEOF\n)\""
        self.assertEqual(rules.decide([], 'bash', {'command': commit})[0], 'allow')
        pushed = rules.decide([], 'bash', {'command': f'{commit} && git push'})
        self.assertEqual(pushed[:2], ('ask', 'publishes commits'))

    def test_a_heredoc_with_no_end_line_or_a_shift_never_swallows_what_follows(self):
        for cmd in ('x="$(cat <<EOF\nhi\nEOF)" && git push', 'echo $((1<<2\n)) && git push'):
            pushed = rules.decide([], 'bash', {'command': cmd})
            self.assertEqual(pushed[:2], ('ask', 'publishes commits'))

    def test_an_argv_list_is_judged_and_shown_as_the_command_it_runs(self):
        for argv, why in ((['bash', '-lc', 'git push --force origin main'], 'rewrites shared history'),
                          (['bash', '-lc', 'rm -rf /tmp/x'], 'deletes files recursively')):  # fmt: skip
            self.assertEqual(rules.decide([], 'exec_command', {'cmd': argv})[:2], ('ask', why))
            self.assertEqual(rules.subject('exec_command', {'cmd': argv})[1],
                             f"bash -lc '{argv[2]}'")  # fmt: skip


class WebTests(unittest.TestCase):
    def test_web_calls_are_of_kind_web_with_their_own_subjects(self):
        self.assertEqual(
            rules.subjects('mcp__varic__web_fetch', {'url': 'https://a.test/x'}),
            ('web', ['web: fetch https://a.test/x']),
        )
        self.assertEqual(
            rules.subjects('web_search', {'queries': ['one', 'two']}),
            ('web', ['web: search one | two']),
        )
        self.assertFalse(rules.outside('web_fetch', {'url': 'file:///etc/passwd'}, '/tmp/w'))

    def test_a_web_rule_blocks_web_fetch_and_a_pattern_names_one_site(self):
        call = ('varic.web_fetch', {'url': 'https://evil.test/p'})
        self.assertEqual(rules.decide([{'pattern': 'web', 'action': 'block'}], *call)[0], 'block')
        rule = [{'pattern': 'web: fetch https://evil.test/*', 'action': 'block'}]
        self.assertEqual(rules.decide(rule, *call)[0], 'block')
        self.assertEqual(rules.decide(rule, 'web_fetch', {'url': 'https://ok.test/'})[0], 'allow')
        self.assertEqual(rules.decide([], *call)[0], 'allow')


if __name__ == '__main__':
    unittest.main()
