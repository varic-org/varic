"""Production's tags are made with a token that may create a ref on an older commit.

1.0.16's finish got 403 creating v1.0.16 with GITHUB_TOKEN: the bump commit's workflow files
differed from main's, and GitHub refuses that ref without the `workflows` permission.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
WF = (ROOT / '.github/workflows/release.yml').read_text()


def finish():
    m = re.search(r'^  finish:\n(.*)', WF, re.S | re.M)
    assert m
    return m.group(1)


class Tagging(unittest.TestCase):
    def test_finish_reads_the_lanes_environment(self):
        self.assertIn('environment: ${{ inputs.lane }}', finish())

    def test_production_tags_with_its_tag_token_and_uat_with_the_job_token(self):
        self.assertIn(
            "GH_TOKEN: ${{ inputs.lane == 'production' && secrets.RELEASE_TAG_TOKEN || github.token }}",
            finish(),
        )

    def test_production_without_the_token_fails_naming_it_and_the_manual_tags(self):
        body = finish()
        self.assertIn('has no RELEASE_TAG_TOKEN', body)
        self.assertIn('git/refs -f ref=refs/tags/$t -f sha=$SHA', body)

    def test_an_existing_tag_is_looked_up_exactly(self):
        # git/refs/tags/v1.0.16 lists every tag it prefixes (v1.0.16-uat.1): a list, not a ref.
        self.assertIn('/ref/tags/{tag}', finish())


if __name__ == '__main__':
    unittest.main()
