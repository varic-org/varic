"""The issue-key rule a repository's own files ask for, read as data: a suggestion, never applied.

python3 -m unittest setup_core.tests.test_naming_rules -v
"""

import os
import unittest

from setup_core import naming_rules as n
from setup_core.tests.test_runtimes_deploy import tree

PR_TITLE = """name: PR
on: pull_request
jobs:
  title:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: amannn/action-semantic-pull-request@v5
        with:
          subjectPattern: ^UF-\\d+ .+$
"""
SEMANTIC_ONLY = PR_TITLE.replace('          subjectPattern: ^UF-\\d+ .+$\n', '').replace(
    '        with:\n', ''
)
JIRA = """jobs:
  lint:
    steps:
      - uses: cleartax/jira-lint@master
        with:
          jira-token: ${{ secrets.JIRA_TOKEN }}
"""
BRANCH = """jobs:
  branch:
    steps:
      - uses: deepakputhraya/action-branch-name@master
        with:
          regex: '([a-z])+\\/[A-Z]+-[0-9]+'
"""
SCRIPT = """jobs:
  title:
    steps:
      - name: Title has a key
        run: |
          echo "${{ github.event.pull_request.title }}" | grep -E '^ENG-[0-9]+'
      - name: Branch has a key
        run: |
          [[ "$GITHUB_HEAD_REF" =~ [A-Z]{2,}-[0-9]+ ]]
"""


class DetectTest(unittest.TestCase):
    def test_nothing_in_a_plain_repo(self):
        self.assertEqual(n.detect(tree({'README.md': 'UF-1 in prose is no rule'})), {})

    def test_commitlint_references_rule_with_key_prefixes(self):
        root = tree({'commitlint.config.js': "module.exports = {rules: {'references-empty': [2, 'never']},\n"
                     "parserPreset: {parserOpts: {issuePrefixes: ['UF-']}}}"})  # fmt: skip
        self.assertEqual(n.detect(root), {'pattern': 'UF-\\d+', 'required_in': ['commits']})

    def test_commitlint_with_github_refs_is_no_key_rule(self):
        root = tree({'.commitlintrc.json': '{"rules": {"references-empty": [2, "never"]}}'})
        self.assertEqual(n.detect(root), {})

    def test_commitlint_in_package_json(self):
        root = tree({'package.json': '{"name": "x", "commitlint": {"rules": {"references-empty": [2, "never"]},'
                     ' "parserPreset": {"parserOpts": {"issuePrefixes": ["ENG-", "OPS-"]}}}}'})  # fmt: skip
        self.assertEqual(n.detect(root)['pattern'], '(?:ENG|OPS)-\\d+')

    def test_husky_commit_msg_hook(self):
        root = tree({'.husky/commit-msg': '#!/bin/sh\ngrep -qE "^[A-Z]+-[0-9]+ " "$1" || exit 1\n'})
        self.assertEqual(n.detect(root), {'pattern': n.GENERIC, 'required_in': ['commits']})

    def test_pr_title_action_with_a_key_pattern(self):
        root = tree({'.github/workflows/pr.yml': PR_TITLE})
        self.assertEqual(n.detect(root), {'pattern': 'UF-\\d+', 'required_in': ['pr_title']})

    def test_a_semantic_title_with_no_key_is_no_key_rule(self):
        self.assertEqual(n.detect(tree({'.github/workflows/pr.yml': SEMANTIC_ONLY})), {})

    def test_jira_lint_and_branch_name_checks(self):
        self.assertEqual(
            n.detect(tree({'.github/workflows/j.yml': JIRA}))['required_in'], ['branch']
        )
        self.assertEqual(
            n.detect(tree({'.github/workflows/b.yaml': BRANCH})),
            {'pattern': n.GENERIC, 'required_in': ['branch']},
        )

    def test_a_run_step_that_tests_the_title_or_branch(self):
        found = n.detect(tree({'.github/workflows/t.yml': SCRIPT}))
        self.assertEqual(found, {'pattern': 'ENG-\\d+', 'required_in': ['branch', 'pr_title']})

    def test_a_symlinked_config_is_never_read(self):
        root = tree({'elsewhere.js': "'references-empty': [2, 'never'], issuePrefixes: ['UF-']"})
        os.symlink(os.path.join(root, 'elsewhere.js'), os.path.join(root, 'commitlint.config.js'))
        self.assertEqual(n.detect(root), {})


if __name__ == '__main__':
    unittest.main()
