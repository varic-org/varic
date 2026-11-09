"""The two output fields the MODEL is not the authority on, on every vendor and plane.

Run from services/:
    python -m unittest llm_core.sources.tests.test_facts -v

Hermetic. Moved from `agentbuilder/test_agent_sources.py` (R330): `with_facts` used to
run on the cloud Anthropic loop only, so the clamp was a property of one vendor. Here it
takes a plain `emit` callable and knows nothing about a plane — the same function every
loop calls on the way out.
"""

import unittest

from ..facts import CONFIDENCE, brief, with_facts


class _Emit:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event)


class TheTwoHonestFields(unittest.TestCase):
    def test_the_resolvers_list_wins_over_the_models(self):
        out = with_facts(
            {'diagnosis': 'x', 'confidence': 'plausible', 'not_reached': ['nothing to report']},
            [{'name': 'replica', 'reason': 'turned off in Integrations'}],
            _Emit(),
        )
        self.assertEqual(out['not_reached'], ['replica — turned off in Integrations'])

    def test_confidence_cannot_top_out_while_a_source_was_missed(self):
        """Enforced by CLAMPING rather than by refusing the parse: failing would throw away
        a real investigation over one word, and re-asking would be asking the model to
        agree about a fact it cannot see."""
        emit = _Emit()
        out = with_facts(
            {'diagnosis': 'x', 'confidence': 'confirmed'},
            [{'name': 'logs', 'reason': 'connection is expired'}],
            emit,
        )
        self.assertEqual(out['confidence'], 'plausible')
        capped = [e for e in emit.events if e['kind'] == 'confidence_capped']
        self.assertEqual(len(capped), 1)
        self.assertEqual(capped[0]['not_reached'], 1)

    def test_the_cap_is_REPORTED_not_quiet(self):
        emit = _Emit()
        with_facts({'confidence': 'confirmed'}, [{'name': 'a', 'reason': 'b'}], emit)
        self.assertIn('cannot be reported as confirmed', emit.events[0]['note'])

    def test_a_lower_confidence_is_left_exactly_as_the_model_set_it(self):
        emit = _Emit()
        out = with_facts({'confidence': 'plausible'}, [{'name': 'a', 'reason': 'b'}], emit)
        self.assertEqual(out['confidence'], 'plausible')
        self.assertEqual(emit.events, [])

    def test_every_source_answering_is_said_positively(self):
        out = with_facts({'confidence': 'confirmed', 'not_reached': ['??']}, [], _Emit())
        self.assertEqual(out['not_reached'], [])
        self.assertEqual(out['confidence'], 'confirmed')

    def test_a_step_with_no_sources_at_all_is_untouched(self):
        self.assertEqual(with_facts({'output': 'free text'}, [], _Emit()), {'output': 'free text'})

    def test_a_non_dict_output_passes_through(self):
        self.assertEqual(with_facts('plain', [{'name': 'a', 'reason': 'b'}], _Emit()), 'plain')

    def test_the_clamp_knows_no_vendor(self):
        """Handshake drops and mid-step drops arrive in the same list as the resolver's
        entries; the function cannot tell them apart and must not try."""
        emit = _Emit()
        out = with_facts(
            {'confidence': 'confirmed'},
            [
                {'name': 'logs', 'reason': 'turned off in Integrations'},
                {'name': 'sentry', 'reason': 'could not be reached (connection refused)'},
            ],
            emit,
        )
        self.assertEqual(out['confidence'], CONFIDENCE[0])
        self.assertEqual(emit.events[0]['not_reached'], 2)


class TheBriefTheModelIsGiven(unittest.TestCase):
    def test_it_names_what_can_be_asked(self):
        self.assertIn('acme logs, sentry', brief([{'name': 'acme logs'}, {'name': 'sentry'}], []))

    def test_it_names_what_cannot_be_asked_AND_why(self):
        got = brief([], [{'name': 'replica', 'reason': 'turned off in Integrations'}])
        self.assertIn('replica (turned off in Integrations)', got)
        self.assertIn('must not read like one built on all of it', got)

    def test_nothing_attached_says_nothing(self):
        self.assertEqual(brief([], []), '')

    def test_an_unreached_source_may_not_be_quoted(self):
        """On a dead-server run Gemini wrote 'echo tool returned: …' for a source that was
        never called (2026-09-12, run 26): the fields were honest and the prose was not.
        The brief now says what to write in its place."""
        got = brief([], [{'name': 'sentry', 'reason': 'could not be reached'}])
        self.assertIn('never called and returned nothing', got)
        self.assertIn("write 'not checked' in its place", got)

    def test_the_knowledge_block_rides_along(self):
        got = brief([{'name': 'a'}], [], 'PROJECT KNOWLEDGE: prefer sentry for errors')
        self.assertIn('prefer sentry for errors', got)


class TheBriefNamesTheCodeToo(unittest.TestCase):
    def test_the_repo_is_named_and_so_is_the_tool(self):
        got = brief([], [], repo='varic-org/checkout-sim')
        self.assertIn('varic-org/checkout-sim', got)
        self.assertIn('read_file', got)

    def test_it_says_to_CONFIRM_from_the_code_rather_than_stop_at_telemetry(self):
        got = brief([{'name': 'honeycomb'}], [], repo='o/r')
        self.assertIn('CONFIRM', got)
        self.assertIn('file:line', got)

    def test_it_forbids_claiming_the_code_was_unavailable_untried(self):
        self.assertIn('without having tried', brief([], [], repo='o/r'))

    def test_a_missing_path_is_pointed_at_the_next_path(self):
        self.assertIn('try another', brief([], [], repo='o/r'))

    def test_no_repo_means_no_repo_line(self):
        got = brief([{'name': 'honeycomb'}], [], repo='')
        self.assertNotIn('read_file', got)
        self.assertIn('honeycomb', got)


class TheBriefSaysHOWToAskWhenTheServerCannotToolCall(unittest.TestCase):
    """Phase 2c. On a server with no tool-calling wire the three catalog tools are
    described in the PROMPT and asked for as a fenced JSON block. That instruction belongs
    in the brief, beside the names of what may be asked: a model told WHICH sources it may
    ask and not HOW is told nothing it can act on."""

    def test_a_prompted_turn_carries_the_protocol_and_the_names(self):
        got = brief([{'name': 'logs'}], [], prompted=True)
        self.assertIn('SOURCES you may ask, by name: logs', got)
        self.assertIn('```json', got)
        self.assertIn('source_call', got)

    def test_an_ordinary_turn_is_byte_identical_to_before(self):
        self.assertEqual(
            brief([{'name': 'logs'}], []), brief([{'name': 'logs'}], [], prompted=False)
        )
        self.assertNotIn('```json', brief([{'name': 'logs'}], []))


if __name__ == '__main__':
    unittest.main()
