"""A member's pass counts every call that member made in the workspace over the last day, an
unpriced one at the ceiling, so a fresh pass is not a fresh budget (`llm_tokens.counted`).

    infra/scripts/backend_tests.sh devtools.tests.test_llm_tokens_2
"""

from django.contrib.auth.models import User
from django.test import TestCase

from boxlink.llm_proxy import _spent
from boxlink.llm_usage import ceiling

from .. import llm_tokens
from ..factories import workspace_for
from ..models import JobLlmToken


class MemberCapTests(TestCase):
    def test_an_unpriced_call_on_an_earlier_pass_counts_toward_today_s_cap(self):
        user = User.objects.create_user('m', 'm@t.com', 'pw')
        ws = workspace_for(user)
        earlier, today = (
            JobLlmToken.objects.get(
                token_hash=llm_tokens.hash_token(llm_tokens.mint_member(user, ws, ['anthropic']))
            )
            for _ in range(2)
        )
        llm_tokens.record(earlier, vendor='anthropic', path='/v1/messages', status=200,
                          input_tokens=1000, output_tokens=500, cost_usd=None)  # fmt: skip
        self.assertEqual(_spent(today), ceiling(1000, 500))
