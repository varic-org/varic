"""What a refused push was refused FOR, and GitHub's own words about it.

`classify_push_failure` reads git's stderr and answers one of a closed set of kinds; the UI
switches on the kind and never sniffs the text itself. The trimmed text is what a person
reads before choosing a new branch name, so it keeps the hook's message and drops git's
progress noise.

    PYTHONPATH=services python -m unittest runner.tests.test_push_failure -v
"""

import ast
import unittest
from pathlib import Path

from runner.push_failure import KINDS, classify_push_failure, trim_server_text

BRANCH = 'feat/add-height-70px-and-min-height-70px-to-t-j5'

# What the client's pre-receive hook printed (the reported failure).
HOOK = f"""Enumerating objects: 9, done.
Counting objects: 100% (9/9), done.
Writing objects: 100% (5/5), 512 bytes | 512.00 KiB/s, done.
remote: Resolving deltas: 100% (3/3), completed with 3 local objects.
remote:
remote: ==========================================================
remote: Branch name "{BRANCH}" is not allowed.
remote: Branch names must match:
remote:   (feat|fix|task|chore|test|refactor)/(UF|PSRE|DDI)-\\d+-.*
remote: Example: feat/UF-1234-add-login-button
remote: ==========================================================
remote:
To https://github.com/acme/web.git
 ! [remote rejected] {BRANCH} -> {BRANCH} (pre-receive hook declined)
error: failed to push some refs to 'https://github.com/acme/web.git'
"""

RULESET = """remote: error: GH013: Repository rule violations found for refs/heads/feat/x-s1.
remote:
remote: - Branch name must match pattern: (feat|fix)/[A-Z]+-\\d+
remote:
To https://github.com/acme/web.git
 ! [remote rejected] feat/x-s1 -> feat/x-s1 (push declined due to repository rule violations)
error: failed to push some refs to 'https://github.com/acme/web.git'
"""

COMMIT_RULE = """remote: Commit abc1234 must reference a ticket in its message.
To https://github.com/acme/web.git
 ! [remote rejected] feat/x-s1 -> feat/x-s1 (pre-receive hook declined)
error: failed to push some refs to 'https://github.com/acme/web.git'
"""

# GitHub push protection: GH013 names the ref, but the rule is about a secret in a commit.
SECRET_SCAN = """remote: error: GH013: Repository rule violations found for refs/heads/feat/add-x-j5.
remote:
remote: - GITHUB PUSH PROTECTION
remote:   —————————————————————————————————————————
remote:     Resolve the following violations before pushing again
remote:
remote:     - Push cannot contain secrets
remote:
remote:       —— GitHub Personal Access Token ——————————————————————
remote:        locations:
remote:          - commit: abc123
To https://github.com/acme/web.git
 ! [remote rejected] feat/add-x-j5 -> feat/add-x-j5 (push declined due to repository rule violations)
error: failed to push some refs to 'https://github.com/acme/web.git'
"""

COMMIT_ON_BRANCH = """remote: Commit message must reference a JIRA key on this branch
To https://github.com/acme/web.git
 ! [remote rejected] feat/x-j5 -> feat/x-j5 (pre-receive hook declined)
"""

# A GitHub ruleset's commit-message pattern: GH013 again, about the MESSAGE.
GH013_COMMIT = """remote: error: GH013: Repository rule violations found for refs/heads/feat/x-s1.
remote: Review all repository rules at https://github.com/acme/web/rules?ref=refs%2Fheads%2Ffeat%2Fx-s1
remote:
remote: - Commit message must match a given regex pattern: ^[A-Z]+-\\d+
remote:     Found 1 violation:
remote:
remote:     abc1234
remote:
 ! [remote rejected] feat/x-s1 -> feat/x-s1 (push declined due to repository rule violations)
"""

# A server hook running the usual commit-msg check on every pushed commit.
COMMIT_MSG_HOOK = """remote: [commit-msg] abc1234: no JIRA issue key found (e.g. UF-123: summary)
 ! [remote rejected] feat/x-s1 -> feat/x-s1 (pre-receive hook declined)
"""

CREATION_RULE = """remote: error: GH013: Repository rule violations found for refs/heads/feat/x-s1.
remote:
remote: - Cannot create ref due to creations being restricted.
remote:
 ! [remote rejected] feat/x-s1 -> feat/x-s1 (push declined due to repository rule violations)
"""

FORBIDDEN = """remote: Permission to acme/web.git denied to someone.
fatal: unable to access 'https://github.com/acme/web.git/': The requested URL returned error: 403
"""

HOOK_403 = """remote: Ticket PSRE-403 is closed; reopen it before pushing.
 ! [remote rejected] feat/x -> feat/x (pre-receive hook declined)
"""

GIT_403 = (
    'remote: Write access to repository not granted.\n'
    "fatal: unable to access 'https://github.com/acme/web.git/': "
    'The requested URL returned error: 403\n'
)

DNS = (
    "fatal: unable to access 'https://github.com/acme/web.git/': "
    'Could not resolve host: github.com\n'
)


class ClassifyTests(unittest.TestCase):
    def test_the_reported_hook_refusal_is_the_branch_name(self):
        kind, text = classify_push_failure(HOOK, BRANCH)
        self.assertEqual(kind, 'branch_refused')
        self.assertEqual(
            text.splitlines(),
            [
                f'Branch name "{BRANCH}" is not allowed.',
                'Branch names must match:',
                '(feat|fix|task|chore|test|refactor)/(UF|PSRE|DDI)-\\d+-.*',
                'Example: feat/UF-1234-add-login-button',
                '(pre-receive hook declined)',
            ],
        )

    def test_a_ruleset_refusal_naming_the_branch_is_the_branch_name(self):
        kind, text = classify_push_failure(RULESET, 'feat/x-s1')
        self.assertEqual(kind, 'branch_refused')
        self.assertIn('GH013', text)
        self.assertTrue(text.endswith('(push declined due to repository rule violations)'))

    def test_a_hook_refusal_about_a_commits_message_is_the_commit(self):
        kind, text = classify_push_failure(COMMIT_RULE, 'feat/x-s1')
        self.assertEqual(kind, 'commit_refused')
        self.assertEqual(
            text,
            'Commit abc1234 must reference a ticket in its message.\n(pre-receive hook declined)',
        )

    def test_a_secret_found_by_push_protection_is_the_push_not_the_name(self):
        kind, text = classify_push_failure(SECRET_SCAN, 'feat/add-x-j5')
        self.assertEqual(kind, 'push_refused')
        self.assertIn('Push cannot contain secrets', text)
        self.assertFalse([ln for ln in text.splitlines() if set(ln) <= {'—', ' '}])
        self.assertIn('—— GitHub Personal Access Token ——————————————————————', text)

    def test_a_commit_rule_that_says_this_branch_is_the_commit_not_the_name(self):
        self.assertEqual(classify_push_failure(COMMIT_ON_BRANCH, 'feat/x-j5')[0], 'commit_refused')

    def test_a_rulesets_commit_message_pattern_is_the_commit(self):
        kind, text = classify_push_failure(GH013_COMMIT, 'feat/x-s1')
        self.assertEqual(kind, 'commit_refused')
        self.assertIn('Commit message must match a given regex pattern', text)

    def test_a_commit_msg_hook_is_the_commit(self):
        self.assertEqual(classify_push_failure(COMMIT_MSG_HOOK, 'feat/x-s1')[0], 'commit_refused')

    def test_a_ruleset_restricting_branch_creation_is_the_name(self):
        self.assertEqual(classify_push_failure(CREATION_RULE, 'feat/x-s1')[0], 'branch_refused')

    def test_a_403_is_the_sign_in(self):
        self.assertEqual(classify_push_failure(FORBIDDEN, 'feat/x'), ('auth', ''))

    def test_a_hook_that_mentions_403_is_not_the_sign_in(self):
        self.assertEqual(classify_push_failure(HOOK_403, 'feat/x')[0], 'push_refused')
        self.assertEqual(classify_push_failure('error: ticket 403 missing', 'feat/x')[0], 'other')

    def test_an_http_403_is_the_sign_in(self):
        self.assertEqual(classify_push_failure(GIT_403, 'feat/x'), ('auth', ''))

    def test_a_dns_failure_is_the_network(self):
        self.assertEqual(classify_push_failure(DNS, 'feat/x'), ('network', ''))

    def test_anything_else_is_other(self):
        self.assertEqual(classify_push_failure('fatal: something odd', 'feat/x'), ('other', ''))


class TrimTests(unittest.TestCase):
    def test_lines_are_capped_and_collapsed(self):
        long = 'remote: ' + 'x' * 300 + '\n' + 'remote: a    b\n'
        lines = trim_server_text(long).splitlines()
        self.assertEqual(len(lines[0]), 200)
        self.assertTrue(lines[0].endswith('…'))
        self.assertEqual(lines[1], 'a b')

    def test_at_most_twelve_lines_and_1200_characters(self):
        text = trim_server_text(''.join(f'remote: line {i} ' + 'y' * 150 + '\n' for i in range(30)))
        self.assertLessEqual(len(text.splitlines()), 12)
        self.assertLessEqual(len(text), 1200)

    def test_the_reason_keeps_its_own_parentheses(self):
        said = 'remote: branch name bad\n ! [remote rejected] a -> a (pre-receive hook declined (code 1))\n'
        self.assertTrue(trim_server_text(said).endswith('(pre-receive hook declined (code 1))'))

    def test_gh_text_has_no_remote_prefix_and_is_kept_whole(self):
        self.assertEqual(
            trim_server_text("GraphQL: Head sha can't be blank\n", remote_only=False),
            "GraphQL: Head sha can't be blank",
        )


class KindsAgreeTests(unittest.TestCase):
    def test_the_backend_stores_exactly_these_kinds(self):
        backend = Path(__file__).resolve().parents[2] / 'backend/devtools/api/delivery.py'
        tree = ast.parse(backend.read_text())
        kinds = next(
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'KINDS'
        )
        self.assertEqual(tuple(kinds), KINDS)


if __name__ == '__main__':
    unittest.main()
