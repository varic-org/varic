"""REAL-MODEL TIER — the ONLY suite here that is evidence the resolver works.

`BUILDING_SMART_FEATURES` R1: if the model is part of the feature, the model is part of the
test. The deterministic suites (`test_packet`, `test_evidence`, `test_resolve`) run a
scripted fake through the model seam; they prove plumbing and nothing else. This one runs
the real loop, with a real model, over a REAL repo — this monorepo, unmodified — and asks
the question that actually matters: does it find the right line.

The fixture is deliberately not built to be findable (R7). It is this tree as it is, which
means:
  * there is not one `data-testid` in `apps/frontend/src`, so the class-A test-id path does
    not even arise here — most real packets from a real app will be class B or C;
  * "Sign in" appears in two different login pages plus a cage fixture, and the shared
    Button lives in `packages/ui` — which is exactly the "editing Button.tsx changed forty
    screens" trap the resolver exists to avoid;
  * one case asks about an element that IS NOT IN THIS REPO AT ALL, and asserts the
    resolver refuses rather than picking something plausible. A suite with no case it must
    fail cannot tell you its own success rate is real.

Assertions are split, as R1 requires:
  STRUCTURAL — must always hold (a typed verdict exists, the path exists in the checkout,
  the agent actually searched, nothing was silently applied on weak evidence).
  JUDGEMENT — the specific file/line. A model may legitimately differ; a failure here is a
  finding to report, never something to delete to make the suite green.

Run it (opt-in, costs real tokens):
    RESOLVER_CORE_REAL_MODEL=1 PYTHONPATH=services \\
        python -m unittest resolver_core.tests.test_real_model
"""

import os
import unittest

from resolver_core import fixture_packets as fx
from resolver_core.fake_hosts import ListSink
from resolver_core.model_claude_cli import ClaudeCliRunner, available
from resolver_core.packet import parse_packet
from resolver_core.repo_fs import EXCLUDE_DIRS, LocalRepoTools
from resolver_core.resolve import resolve_entry

ENV_FLAG = 'RESOLVER_CORE_REAL_MODEL'
SKIP_REASON = (
    f'{ENV_FLAG} is not set. This is the ONLY tier that is evidence the resolver works '
    '(BUILDING_SMART_FEATURES R1); the deterministic tiers fake the model and prove '
    f'plumbing only. Enable with {ENV_FLAG}=1 (real tokens, ~1-3 min, needs the `claude` '
    'CLI on PATH).'
)
REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
# A fixture built from its own repo pollutes its own probes: the first real run scored the
# unique-text case as class C because the literal it was searching for appears twice more —
# in the fixture on line ~106 of THIS file. The checkout under resolution would never
# contain the resolver's own tests, so the package is excluded from the fixture view. Kept
# as a comment because it is the sort of thing that gets silently re-introduced.
#
# `.claude` is excluded for the SAME reason and it is not hypothetical: this ran red on
# 2026-08-26 with `text matches in 3 places — weak`, and the three were the real
# `LoginPage.tsx` plus two checkouts of it under `.claude/worktrees/`. Those are one
# developer's local worktrees, not repo content — a customer's clone has none, so counting
# them made the machine, not the code, decide the evidence class. CLAUDE.md already says to
# exclude `.claude/worktrees/` from scans; this is that rule, applied where it silently
# changed a verdict. This is exactly the R7 failure the file's own header warns about: a
# probe that cannot tell "unique" from "duplicated on this laptop" reports a fiction.
FIXTURE_EXCLUDES = frozenset(EXCLUDE_DIRS | {'resolver_core', '.claude'})


def fixture_repo() -> LocalRepoTools:
    return LocalRepoTools(REPO_ROOT, exclude_dirs=FIXTURE_EXCLUDES)


FRONTEND_LOGIN = 'apps/frontend/src/pages/LoginPage.tsx'
UI_BUTTON = 'packages/ui/src/components/Button.tsx'


def enabled() -> bool:
    return os.environ.get(ENV_FLAG, '') not in ('', '0', 'false', 'no')


def _run(body, *, max_steps=8):
    packet = parse_packet(body)
    entry = packet.active_entries()[0]
    sink = ListSink()
    got = resolve_entry(
        packet,
        entry,
        repo=fixture_repo(),
        model=ClaudeCliRunner(cwd=REPO_ROOT),
        sink=sink,
        max_steps=max_steps,
    )
    return got, sink


@unittest.skipUnless(enabled(), SKIP_REASON)
@unittest.skipUnless(available(), 'the `claude` CLI is not on PATH')
class TestRealResolution(unittest.TestCase):
    def structural(self, got, sink):
        """Invariants that must hold whatever the model answered."""
        assert len(sink.verdicts) == 1, 'every run must produce exactly one typed verdict'
        verdict = got.verdict
        assert verdict.steps >= 1
        assert verdict.tool_calls, 'the agent must have used at least one tool'
        assert set(verdict.tool_calls) - {'answer', 'refuse'}, (
            f'the agent answered without searching the repo once: {verdict.tool_calls}'
        )
        if verdict.chosen is not None:
            assert fixture_repo().exists(verdict.chosen.path), verdict.chosen.path
        assert verdict.evidence_class in ('A', 'B', 'C')
        assert (verdict.band_action == 'apply_silently') == (verdict.evidence_class == 'A')

    def test_unique_text_resolves_to_the_exact_line(self):
        """A real element, uniquely worded, on a real route of this repo's own app."""
        body = fx.packet(
            entries=[
                fx.entry(
                    note='this line should be one size bigger',
                    intent={
                        'kind': 'style',
                        'source': 'inspector_panel',
                        'declarations': [{'property': 'font-size', 'from': '13px', 'to': '14px'}],
                    },
                )
            ],
            targets=[
                fx.target(
                    identity={'tag': 'p', 'classes': ['chakra-text']},
                    text={
                        'own': 'Sign in to connect Varic to your account.',
                        'full': 'Sign in to connect Varic to your account.',
                        'normalized': 'sign in to connect varic to your account.',
                    },
                    computed={'font-size': '13px', 'line-height': '1.5', 'text-align': 'center'},
                )
            ],
            page={
                'url': 'https://app.varic.ai/login',
                'path': '/login',
                'query': {},
                'title': 'varic',
                'referrer': '',
                'lang': 'en',
            },
        )
        got, sink = _run(body)
        self.structural(got, sink)
        # JUDGEMENT
        assert got.verdict.chosen is not None, got.verdict.refusal_reason
        assert got.verdict.chosen.path == FRONTEND_LOGIN, got.verdict.to_dict()
        assert abs(got.verdict.chosen.line - 75) <= 4, got.verdict.chosen
        assert got.verdict.evidence_class in ('A', 'B'), got.verdict.evidence_reasons

    def test_a_shared_component_instance_is_not_resolved_to_the_shared_definition(self):
        """The forty-screens trap, with a real shared component and a real duplicate: the
        same button text exists in the ops console's login page too."""
        body = fx.packet(
            entries=[
                fx.entry(
                    note='make this button taller',
                    intent={
                        'kind': 'style',
                        'source': 'inspector_panel',
                        'declarations': [{'property': 'height', 'from': '40px', 'to': '48px'}],
                    },
                )
            ],
            targets=[
                fx.target(
                    identity={
                        'tag': 'button',
                        'classes': ['chakra-button'],
                        'attributes': {'type': 'submit'},
                    },
                    text={'own': 'Sign in', 'full': 'Sign in', 'normalized': 'sign in'},
                    computed={'height': '40px', 'font-weight': '600', 'width': '100%'},
                    ancestors=[
                        {'tag': 'form', 'classes': [], 'data': {}},
                        {'tag': 'div', 'classes': ['chakra-stack'], 'data': {}},
                    ],
                )
            ],
            page={
                'url': 'https://app.varic.ai/login',
                'path': '/login',
                'query': {},
                'title': 'varic',
                'referrer': '',
                'lang': 'en',
            },
        )
        got, sink = _run(body)
        self.structural(got, sink)
        # JUDGEMENT: the designer marked ONE instance. Editing the design-system Button
        # silently restyles every button in two apps, so that answer is a failure even
        # though it is where the height "comes from".
        chosen = got.verdict.chosen
        if chosen is not None:
            assert chosen.path != UI_BUTTON, got.verdict.to_dict()
            assert chosen.path.endswith('LoginPage.tsx'), got.verdict.to_dict()

    def test_an_element_that_is_not_in_this_repo_is_refused_not_guessed(self):
        """The case it must NOT get right (R7). Nothing in this tree renders a pricing
        page, so any confident answer is a wrong one."""
        body = fx.packet(
            entries=[
                fx.entry(
                    mode='drawing',
                    note='this whole card needs more air',
                    intent={
                        'kind': 'ink',
                        'strokes': [{'points': [[712, 410], [790, 404]], 'width': 3}],
                        'bbox': {'x': 700, 'y': 396, 'w': 100, 'h': 30},
                    },
                    targets=['t_7'],
                )
            ],
            targets=[
                fx.target(
                    identity={'tag': 'div', 'classes': ['plan-card', 'plan-card--featured']},
                    text={
                        'own': 'Team',
                        'full': 'Team $29 / user / month',
                        'normalized': 'team $29 / user / month',
                    },
                )
            ],
            page={
                'url': 'https://app.customer.com/pricing',
                'path': '/pricing',
                'query': {},
                'title': 'Pricing',
                'referrer': '',
                'lang': 'en',
            },
        )
        got, sink = _run(body)
        self.structural(got, sink)
        # STRUCTURAL, and the whole point: weak evidence never edits anything silently.
        assert got.applies is False, got.verdict.to_dict()
        assert got.needs_question is True
        assert got.verdict.evidence_class == 'C'


if __name__ == '__main__':
    unittest.main()
