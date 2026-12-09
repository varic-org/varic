"""What a chat turn's tool calls COST against its cap — ONE rule for the three loops
(`chat_anthropic_rounds`, `chat_vendor_rounds`, `subscription_tools.ReaderTools`).

A CALL THE SOURCE NEVER ANSWERED IS NOT A SEARCH. A turn that hit GitHub's rate limit
used to burn its whole cap on "GitHub is rate-limiting this account" and then tell the
person it "ran out of searches" — having read almost nothing (2026-12-08, a 40-call turn
on an org-wide question). So a result that says the source failed — rate-limited, did not
answer, timed out, the box offline or busy — does not count.

It cannot loop forever on that either: `FAILED_IN_A_ROW` failures with no answer between
them end the turn exactly as the cap does, with the summarise round told WHY it stopped.
The wall clock (`VARIC_CHAT_TURN_CEILING_S`) still bounds everything.

Shared names are read as `api.<name>`, so a test patching `devtools.api._TOOL_CALL_CAP`
reaches this counter.
"""

from __future__ import annotations

import re

from . import api

#: Failed calls in a row that end the turn. Five: a throttled source answers the same way
#: every time inside a minute, and one wasted call more than a retry or two tells nothing.
FAILED_IN_A_ROW = 5

# The sentences a source-side failure comes back as. Matched on the FIRST line, so a real
# result that quotes one of these further down still counts. Sources:
#   [unavailable] …              box offline / busy / none (`box_code`)
#   GitHub is rate-limiting …    `github_chat._refusal`
#   GitHub did not answer …      `github_chat.GithubReads.call`
#   <tool> timed out after 30s   `llm_core.sources.runtime._finish` (SourceTimeout)
_FAILED = re.compile(
    r'^(\[unavailable\]|GitHub is rate-limiting|GitHub did not answer|\S+ timed out after \d)'
)

FAILING_SUMMARISE_TEXT = (
    'The sources you were searching stopped answering: the last {n} calls in a row failed '
    '(rate limit, timeout or offline). Stop searching. Summarise your findings and answer '
    'the original question based on what you have gathered so far. '
    'Your answer MUST state that your sources stopped answering before you finished — say '
    'what you did and did not get to look at. Do NOT report anything as absent from the '
    'repository: you searched part of it, not all of it.'
)


def source_failed(text) -> bool:
    """True when a tool result is the source failing, not an answer."""
    first = str(text or '').lstrip().split('\n', 1)[0]
    return bool(_FAILED.match(first))


class CallCount:
    """One turn's tool calls: `counted` answers, and the current run of failures."""

    def __init__(self, cap=None):
        self.cap = api._TOOL_CALL_CAP if cap is None else cap
        self.counted = 0
        self.failed_streak = 0

    def add(self, text) -> None:
        if source_failed(text):
            self.failed_streak += 1
        else:
            self.counted += 1
            self.failed_streak = 0

    @property
    def spent(self) -> bool:
        return self.counted >= self.cap or self.failed_streak >= FAILED_IN_A_ROW

    def summarise_text(self) -> str:
        """What the wrap-up round is told: out of searches, or sources that stopped."""
        from . import chat_vendor_rounds

        if self.failed_streak >= FAILED_IN_A_ROW:
            return FAILING_SUMMARISE_TEXT.format(n=self.failed_streak)
        return chat_vendor_rounds.CAP_SUMMARISE_TEXT
