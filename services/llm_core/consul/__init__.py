"""The council core both planes convene (docs/private/ONE_MODEL_LAYER_PLAN.md, the consul rung).

Until this module, the consul was written twice — `devtools/api/consul.py` (cloud) and
`orchestrator/web_chat_actions.py` (local) — and the two had drifted into different
features: cloud convened six independent persona voices on hardcoded Anthropic, local
folded the whole roster into one provider-aware completion. The plan ratified that the
shape is decided AT this rung.

SHAPE — six independent persona voices, provider-aware. This is the agent-default
recorded at migration, PENDING RATIFICATION: each voice votes on its own real
brief (D4 — six identical stubs are not a council), and the model call is a seam the
plane supplies, so the vendor the project actually selected is the vendor that answers.

The seam is `complete_fn(system, prompt) -> text`. This module never talks to a vendor,
a framework, or a host — `test_llm_core_purity` enforces that — so the cloud plane hands
it its Anthropic HTTP client and the local plane its Agent SDK runner, and the votes,
the prompts, the partial-loss disclosure and the total-loss refusal are the same code
everywhere.

Two D4 lessons are load-bearing here and must not regress:

- Persona briefs are found by SEARCHING UPWARD for `.claude/agents`, never by counting
  levels — a fixed count is right on the host and wrong in the container (the app at
  /app, the mount at /app/.claude), which is exactly how six stubs shipped unnoticed.
- The partial-loss disclosure is emitted BY CODE (`absence_notice`), never asked of the
  synthesis model — a disclosure the model could decline to make is not a disclosure.
  Total loss refuses (`CouncilCannotConvene`) before anything is spent.
"""

import concurrent.futures
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

ROSTER = (
    ('architect', 'architectural perspective — scalability, boundaries, long-term tradeoffs'),
    ('bossbaby', 'product perspective — requirements, scope, and why'),
    ('bughunter', 'QA perspective — adversarial, edge cases, what breaks'),
    ('codezilla', 'implementation perspective — how to ship it tight and fast'),
    ('designer', 'UX perspective — visual direction and user interactions'),
    ('auditor', 'codebase perspective — conventions, rules, existing patterns'),
)

# The transcript is folded into each vote prompt, so it has to be bounded. Oldest turns
# are dropped first — a council reasons about the decision on the table.
MAX_CONTEXT_CHARS = 60_000

SYNTHESIS_SYSTEM = (
    'You are Archduke, synthesizing a multi-persona council into a structured '
    'recommendation. Be concrete and attribute disagreements explicitly.'
)

# Enough ascent to cross `<repo>/services/<pkg>` → `<repo>` with room to spare, and few
# enough that a misconfigured start cannot walk out to `/` and adopt a stray match.
_MAX_ASCENT = 4


class CouncilCannotConvene(Exception):
    """Total loss: not one persona brief could be read. Raised BEFORE any spend.

    Six identical stubs would answer alike and the synthesis would then report
    disagreement between voices that were never distinct — bought with six model calls
    and a synthesis. Losing ONE voice is a degraded council and still worth having;
    losing all six is not a council at all, and refusing is both cheaper and visible to
    whoever deploys, which is how a missing mount gets fixed."""

    def __init__(self, absent):
        self.absent = list(absent)
        super().__init__(
            'The council cannot convene: no persona definitions are installed on this '
            'host. This is a deployment problem, not something to retry.'
        )


def find_agents_dir(start) -> Path:
    """The nearest `.claude/agents` at or above `start` — or where it would be, never
    None, so a caller can put the path it looked in into an error message.

    Searches for `.claude/agents` directly rather than for `.claude` and then appending,
    because an EMPTY `.claude` higher up the tree would otherwise win the search and
    answer with a directory that holds nothing."""
    base = Path(start).resolve()
    for candidate in (base, *base.parents[:_MAX_ASCENT]):
        found = candidate / '.claude' / 'agents'
        if found.is_dir():
            return found
    return base / '.claude' / 'agents'


def load_brief(agents_dir, persona: str) -> str | None:
    """The persona's own agent definition, or None when it cannot be read.

    None is the point. The cloud plane used to fall back to
    `f'You are {persona}. Evaluate the decision from your perspective.'` while the
    agents path pointed at a directory the 2026-06-24 monorepo regroup left behind — so
    EVERY persona took that branch and every council since was six identical stubs. A
    council that cannot load a voice has to say so; a stub is how it says nothing
    instead."""
    try:
        return (Path(agents_dir) / f'{persona}.md').read_text(encoding='utf-8')
    except OSError:
        return None


def convene(agents_dir) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(the personas that have a real brief, the names of the ones that do not).

    Raises `CouncilCannotConvene` when NOBODY seats — before the caller spends
    anything on votes."""
    seated, absent = [], []
    for persona, role in ROSTER:
        brief = load_brief(agents_dir, persona)
        if brief is None:
            absent.append(persona)
        else:
            seated.append((persona, role, brief))
    if not seated:
        raise CouncilCannotConvene(absent)
    return seated, absent


def bounded_context(messages, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """The conversation as one bounded block, newest-first survivorship.

    `messages` is (role, content) pairs, oldest first — the shape both planes' stores
    reduce to."""
    lines, total = [], 0
    for role, content in reversed(list(messages)):
        line = f'[{role.upper()}]: {content}'
        total += len(line)
        if total > max_chars and lines:
            break
        lines.append(line)
    lines.reverse()
    return '\n'.join(lines)


def vote_prompt(persona: str, decision: str, context: str) -> str:
    return (
        f'Decision under review:\n{decision}\n\n'
        f'Conversation context:\n{context}\n\n'
        f'Respond in this exact format (no preamble):\n'
        f'Verdict: proceed|proceed_with_changes|rethink\n'
        f'Analysis: <your full analysis as {persona}>'
    )


def parse_vote(persona: str, role: str, text: str) -> dict:
    text = (text or '').strip()
    verdict = 'proceed_with_changes'
    analysis = text
    for line in text.splitlines():
        s = line.strip()
        if s.lower().startswith('verdict:'):
            v = s.split(':', 1)[1].strip().lower()
            if v in ('proceed', 'proceed_with_changes', 'rethink'):
                verdict = v
        elif s.lower().startswith('analysis:'):
            analysis = s.split(':', 1)[1].strip()
    return {'persona': persona, 'role': role, 'verdict': verdict, 'analysis': analysis}


def run_votes(seated, decision: str, context: str, complete_fn) -> tuple[list[dict], list[str]]:
    """Every seated voice votes INDEPENDENTLY, in parallel, on its own brief.

    `complete_fn(system, prompt) -> text` is the plane's model call — the whole
    provider-awareness of the council lives behind it. A voice whose call raises lands
    in `no_answer` rather than sinking the council; the caller owes the user that list
    (`absence_notice`)."""
    votes, no_answer = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(seated)) as executor:
        futures = {
            executor.submit(complete_fn, brief, vote_prompt(persona, decision, context)): persona
            for persona, role, brief in seated
        }
        roles = dict(ROSTER)
        for future in concurrent.futures.as_completed(futures):
            persona = futures[future]
            try:
                votes.append(parse_vote(persona, roles[persona], future.result()))
            except Exception:
                logger.exception('consul: persona %s failed to answer', persona)
                no_answer.append(persona)
    return votes, no_answer


def absence_notice(no_brief, no_answer, heard: int) -> str:
    """The disclosure, emitted by CODE and never asked of the synthesis model.

    A council names who it heard. The two reasons a voice is missing are different
    facts and the user is owed both: a definition this host cannot read is an operator
    problem, a persona that failed to answer is a transient one."""
    clauses = []
    if no_brief:
        clauses.append(
            f'{", ".join(no_brief)} could not be convened — '
            f'their persona definitions are unavailable on this host'
        )
    if no_answer:
        clauses.append(f'{", ".join(no_answer)} could not be convened — they did not answer')
    return (
        f'> **Not a full council.** {"; ".join(clauses)}. '
        f'What follows heard {heard} of {len(ROSTER)} voices.\n\n'
    )


def synthesis_prompt(decision: str, votes) -> str:
    voices_block = '\n\n'.join(
        f'=== {p["persona"].upper()} ({p["role"]}) ===\n'
        f'Verdict: {p["verdict"]}\n'
        f'Analysis: {p["analysis"]}'
        for p in votes
    )
    tally = {'proceed': 0, 'proceed_with_changes': 0, 'rethink': 0}
    for p in votes:
        if p['verdict'] in tally:
            tally[p['verdict']] += 1
    tally_str = ', '.join(f'{v} {k.replace("_", " ").title()}' for k, v in tally.items() if v > 0)
    voices_heard = '\n'.join(f'- {p["persona"]} ({p["role"]})' for p in votes)

    return (
        f'Decision under review:\n{decision}\n\n'
        f'Persona outputs:\n{voices_block}\n\n'
        f'Tally: {tally_str}\n\n'
        f'Voices heard:\n{voices_heard}\n\n'
        f'Synthesize all voices into the following exact markdown format. '
        f'Do not add any text before the ## Council heading.\n\n'
        f'## Council\n\n'
        f'### Decision under review\n'
        f'[one sentence restatement]\n\n'
        f'### Voices heard\n'
        f'{voices_heard}\n\n'
        f'### Strongest case for proceeding\n'
        f'[2-3 bullet points]\n\n'
        f'### Strongest case against\n'
        f'[2-3 bullet points]\n\n'
        f'### Tally\n'
        f'{tally_str}\n\n'
        f'### Where the voices agree\n'
        f'[bullet points]\n\n'
        f'### Where the voices disagree\n'
        f'[call out divergences explicitly — who said what]\n\n'
        f'### Top 3 risks across all voices\n'
        f'1. ...\n2. ...\n3. ...\n\n'
        f'### Strongest alternative on the table\n'
        f'[one paragraph]\n\n'
        f'### Recommendation\n'
        f'- **Verdict:** proceed / proceed with changes / rethink\n'
        f'- **Why:** ...\n'
        f'- **If proceeding, change first:** ...\n'
        f'- **If rethinking, try instead:** ...\n'
        f'- **What would change the verdict:** ...'
    )
