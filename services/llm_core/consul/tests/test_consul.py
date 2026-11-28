"""The shared council core convenes real voices, or says exactly which ones it could not.

Hermetic — the model call is a recording fake handed through the `complete_fn` seam, so
this suite runs on every plane with zero network and zero host imports. What it pins is
the consul rung's contract (llm_core/consul/__init__.py docstring):

- six voices, and each vote carries its persona's OWN brief — the D4 defect was six
  identical stubs, which a "did we load something" check would have passed;
- partial loss degrades AND names the missing voices, in code, not by asking the model;
- total loss refuses before a single call is spent;
- the briefs are the real persona files when present, and a refusal when absent.

The partial-loss test hardcodes 'heard 5 of 6' on purpose: drop any voice from ROSTER
and it fails — that is the mutation this file exists to catch.

Run from services/:
    python -m unittest llm_core.consul.tests.test_consul -v
"""

import tempfile
import unittest
from pathlib import Path

from llm_core import consul


class _Seam:
    """A recording complete_fn: (system, prompt) pairs in, canned vote out."""

    def __init__(self, text='Verdict: proceed\nAnalysis: looks fine'):
        self.text = text
        self.calls = []

    def __call__(self, system, prompt):
        self.calls.append((system, prompt))
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


class _AgentsDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.agents = Path(self.tmp.name) / '.claude' / 'agents'
        self.agents.mkdir(parents=True)
        for persona, role in consul.ROSTER:
            (self.agents / f'{persona}.md').write_text(
                f'# {persona}\nA {role} brief, distinct to {persona}.\n', encoding='utf-8'
            )


class RosterTests(unittest.TestCase):
    def test_six_voices_no_more_no_fewer(self):
        self.assertEqual(len(consul.ROSTER), 6)
        self.assertEqual(len({p for p, _ in consul.ROSTER}), 6)


class ConveneTests(_AgentsDirCase):
    def test_briefs_come_from_the_real_persona_files(self):
        seated, absent = consul.convene(self.agents)
        self.assertEqual(absent, [])
        self.assertEqual([p for p, _r, _b in seated], [p for p, _r in consul.ROSTER])
        for persona, _role, brief in seated:
            self.assertEqual(brief, (self.agents / f'{persona}.md').read_text(encoding='utf-8'))

    def test_total_loss_raises_before_any_call_is_spent(self):
        """No readable brief for anyone is not a degraded council, it is no council —
        and the refusal must land before the seam is ever invoked."""
        seam = _Seam()
        with self.assertRaises(consul.CouncilCannotConvene) as ctx:
            seated, _absent = consul.convene(Path(self.tmp.name) / 'nonexistent')
            consul.run_votes(seated, 'ship it', '', seam)  # unreachable by design
        self.assertEqual(seam.calls, [], 'nothing may be spent on a council that cannot convene')
        self.assertEqual(sorted(ctx.exception.absent), sorted(p for p, _ in consul.ROSTER))
        self.assertIn('cannot convene', str(ctx.exception))

    def test_an_empty_dot_claude_higher_up_does_not_win_the_search(self):
        """D4's second trap: search for `.claude/agents` directly — an empty `.claude`
        nearer the start must not shadow the one that holds the briefs."""
        (Path(self.tmp.name) / 'mid' / '.claude').mkdir(parents=True)
        start = Path(self.tmp.name) / 'mid' / 'deep'
        start.mkdir()
        # .resolve(): the search resolves its start, and macOS tempdirs live behind
        # the /var → /private/var symlink.
        self.assertEqual(consul.find_agents_dir(start), self.agents.resolve())

    def test_the_upward_search_finds_this_repos_agents_dir(self):
        """From llm_core itself the search must cross services/ to the repo's own
        `.claude/agents` — the container-vs-host lesson: never count levels."""
        found = consul.find_agents_dir(Path(__file__).parent.parent)
        self.assertTrue(found.is_dir(), found)
        self.assertEqual((found.parent.name, found.name), ('.claude', 'agents'), found)
        # Any seat will do: the open-source tree ships a subset of the roster.
        self.assertTrue(any((found / f'{p}.md').is_file() for p, _ in consul.ROSTER), found)


class VoteTests(_AgentsDirCase):
    def test_each_voice_votes_on_its_own_distinct_brief(self):
        """What separates a council from one model answering six times is that the
        briefs disagree — the assertion the D4 stub would have failed."""
        seated, _absent = consul.convene(self.agents)
        seam = _Seam()
        votes, no_answer = consul.run_votes(seated, 'ship it', '[USER]: ctx', seam)
        self.assertEqual(no_answer, [])
        self.assertEqual(len(votes), len(consul.ROSTER))
        systems = [system for system, _prompt in seam.calls]
        self.assertEqual(len(set(systems)), len(consul.ROSTER), 'six voices, six briefs')
        self.assertEqual(sorted(systems), sorted(b for _p, _r, b in seated))
        for _system, prompt in seam.calls:
            self.assertIn('Decision under review:\nship it', prompt)
            self.assertIn('[USER]: ctx', prompt)

    def test_verdicts_are_parsed_and_carried_into_the_synthesis_prompt(self):
        seated, _absent = consul.convene(self.agents)
        votes, _ = consul.run_votes(
            seated, 'ship it', '', _Seam('Verdict: rethink\nAnalysis: no, and here is why')
        )
        self.assertEqual({v['verdict'] for v in votes}, {'rethink'})
        prompt = consul.synthesis_prompt('ship it', votes)
        self.assertIn('6 Rethink', prompt)
        for persona, _role in consul.ROSTER:
            self.assertIn(f'=== {persona.upper()}', prompt)

    def test_a_voice_that_raises_lands_in_no_answer_not_in_the_rubble(self):
        seated, _absent = consul.convene(self.agents)

        def flaky(system, prompt):
            if 'bughunter' in system:
                raise RuntimeError('boom')
            return 'Verdict: proceed\nAnalysis: ok'

        with self.assertLogs(level='ERROR'):
            votes, no_answer = consul.run_votes(seated, 'ship it', '', flaky)
        self.assertEqual(no_answer, ['bughunter'])
        self.assertEqual(len(votes), len(consul.ROSTER) - 1)


class DisclosureTests(_AgentsDirCase):
    def test_partial_loss_names_the_missing_voice_in_the_output(self):
        """One unreadable file must not throw away the other five — but the user is
        told, by CODE, which voice is absent and how many were heard. Hardcoded
        'heard 5 of 6': dropping a voice from ROSTER must fail here."""
        (self.agents / 'auditor.md').unlink()
        seated, absent = consul.convene(self.agents)
        self.assertEqual(absent, ['auditor'])
        seam = _Seam()
        votes, no_answer = consul.run_votes(seated, 'ship it', '', seam)
        notice = consul.absence_notice(absent, no_answer, len(votes))
        self.assertIn('auditor', notice)
        self.assertIn('could not be convened', notice)
        self.assertIn('heard 5 of 6 voices', notice)

    def test_a_full_council_owes_no_notice(self):
        seated, absent = consul.convene(self.agents)
        self.assertEqual(absent, [])
        self.assertEqual(len(seated), 6)


if __name__ == '__main__':
    unittest.main()
