"""Structured sherlock→worker handoff (Enhancement #4) — runner-side tests.

Covers the pure, isolated units: render_premap_handoff formatting (incl. empty-field
omission) and the parse→coerce fail-soft path (garbage/empty/partial/wrong-typed JSON
→ a safe PreMapHandoff, never raises). The whole point is that the structured layer can
NEVER make the worker prompt worse than today's prose map.

Also covers _assistant_text_from_stream_json (the stream-json text extractor that lets
the #4 handoff actually fire): it pulls assistant text out of Claude Code's newline-
delimited stream-json so the fenced ```json block reaches _parse_premap_handoff un-escaped,
and returns '' (never raises) on garbage so the caller falls back to the raw join.
"""

import json
import time
import unittest

from runner.main import (
    PreMapHandoff,
    _assistant_text_from_stream_json,
    _coerce_handoff,
    _handoff_has_content,
    _parse_premap_handoff,
    render_premap_handoff,
)


class TestRenderPremapHandoff(unittest.TestCase):
    def test_full_handoff_renders_all_labeled_lines(self):
        h = PreMapHandoff(
            relevant_files=['a.py', 'b.py'],
            where_to_change='inside foo()',
            conventions=['snake_case', 'fail-soft'],
            risks=['races'],
            notes='watch the lock',
        )
        out = render_premap_handoff(h)
        self.assertTrue(out.startswith('PRE-MAP (structured handoff from Sherlock — honor these):'))
        self.assertIn('• Where the change goes: inside foo()', out)
        self.assertIn('• Relevant files: a.py, b.py', out)
        self.assertIn('• Conventions to follow: snake_case, fail-soft', out)
        self.assertIn('• Risks/gotchas: races', out)
        self.assertIn('• Notes: watch the lock', out)

    def test_empty_fields_are_omitted(self):
        h = PreMapHandoff(relevant_files=['only.py'])
        out = render_premap_handoff(h)
        self.assertIn('• Relevant files: only.py', out)
        self.assertNotIn('Where the change goes', out)
        self.assertNotIn('Conventions', out)
        self.assertNotIn('Risks/gotchas', out)
        self.assertNotIn('Notes', out)

    def test_all_empty_renders_only_header(self):
        out = render_premap_handoff(PreMapHandoff())
        self.assertEqual(out, 'PRE-MAP (structured handoff from Sherlock — honor these):')

    def test_handoff_has_content(self):
        self.assertFalse(_handoff_has_content(PreMapHandoff()))
        self.assertTrue(_handoff_has_content(PreMapHandoff(notes='x')))
        self.assertTrue(_handoff_has_content(PreMapHandoff(relevant_files=['a'])))


class TestParseHandoffFailSoft(unittest.TestCase):
    def test_garbage_and_empty_return_empty_no_raise(self):
        for bad in ('', 'just prose, no json here', '{not valid json', '```json\n{broken```'):
            h = _parse_premap_handoff(bad)
            self.assertIsInstance(h, PreMapHandoff)
            self.assertFalse(_handoff_has_content(h))

    def test_fenced_json_parses(self):
        out = (
            'some prose map here\n'
            '```json\n'
            '{"relevant_files": ["x.py", "y.py"], "where_to_change": "in bar", '
            '"conventions": ["named exports"], "risks": [], "notes": ""}\n'
            '```\n'
        )
        h = _parse_premap_handoff(out)
        self.assertEqual(h.relevant_files, ['x.py', 'y.py'])
        self.assertEqual(h.where_to_change, 'in bar')
        self.assertEqual(h.conventions, ['named exports'])
        self.assertEqual(h.risks, [])
        self.assertEqual(h.notes, '')

    def test_last_json_object_wins(self):
        out = '{"notes": "first"}\nmore prose\n{"notes": "second"}'
        h = _parse_premap_handoff(out)
        self.assertEqual(h.notes, 'second')

    def test_partial_and_wrong_typed_fields_coerce_per_field(self):
        # where_to_change is a number, relevant_files has a non-str + an empty str.
        out = '{"relevant_files": ["keep.py", "", 7], "where_to_change": 5, "risks": "not-a-list"}'
        h = _parse_premap_handoff(out)
        self.assertEqual(h.relevant_files, ['keep.py'])  # non-str/empty dropped
        self.assertEqual(h.where_to_change, '')  # wrong type → empty for THIS field only
        self.assertEqual(h.risks, [])  # wrong type → empty list
        # but the object as a whole survived
        self.assertTrue(_handoff_has_content(h))

    def test_coerce_on_non_dict_safe(self):
        self.assertFalse(_handoff_has_content(_coerce_handoff({})))


class TestCoerceHandoffPerFieldTyping(unittest.TestCase):
    """Each field independently coerced: a wrong-typed or null field becomes empty for
    THAT field only and never poisons its neighbours or raises."""

    def test_str_where_list_expected_becomes_empty_list(self):
        h = _coerce_handoff({'relevant_files': 'a.py, b.py', 'conventions': 'snake'})
        self.assertEqual(h.relevant_files, [])
        self.assertEqual(h.conventions, [])

    def test_dict_or_list_where_str_expected_becomes_empty_str(self):
        h = _coerce_handoff({'where_to_change': {'k': 'v'}, 'notes': ['a', 'b']})
        self.assertEqual(h.where_to_change, '')
        self.assertEqual(h.notes, '')

    def test_null_fields_become_empty(self):
        h = _coerce_handoff(
            {
                'relevant_files': None,
                'where_to_change': None,
                'conventions': None,
                'risks': None,
                'notes': None,
            }
        )
        self.assertEqual(h.relevant_files, [])
        self.assertEqual(h.where_to_change, '')
        self.assertEqual(h.conventions, [])
        self.assertEqual(h.risks, [])
        self.assertEqual(h.notes, '')
        self.assertFalse(_handoff_has_content(h))

    def test_one_bad_field_does_not_discard_the_good_ones(self):
        # where_to_change is the wrong type, but relevant_files survives.
        h = _coerce_handoff({'relevant_files': ['keep.py'], 'where_to_change': 123})
        self.assertEqual(h.relevant_files, ['keep.py'])
        self.assertEqual(h.where_to_change, '')
        self.assertTrue(_handoff_has_content(h))

    def test_list_with_mixed_garbage_keeps_only_nonempty_strs(self):
        h = _coerce_handoff({'relevant_files': ['a.py', '', '  ', 7, None, {'x': 1}, 'b.py']})
        self.assertEqual(h.relevant_files, ['a.py', 'b.py'])

    def test_extra_unknown_keys_ignored(self):
        h = _coerce_handoff({'notes': 'ok', 'totally_unknown': 'ignored', 42: 'weird key'})
        self.assertEqual(h.notes, 'ok')
        self.assertTrue(_handoff_has_content(h))


class TestParseHandoffAdversarial(unittest.TestCase):
    """Hostile JSON shapes the regex+json.loads path must survive: deeply nested, huge,
    truncated mid-object, and a brace-bomb. All → empty handoff, no raise, bounded time."""

    def test_deeply_nested_object_no_raise(self):
        nested = '{' + '"a":{' * 300 + '"x":1' + '}' * 300 + '}'
        t0 = time.time()
        h = _parse_premap_handoff(nested)
        dt = time.time() - t0
        # non-greedy {..*?..} matches the innermost {"x":1}: valid JSON, but not handoff-shaped.
        self.assertFalse(_handoff_has_content(h))
        self.assertLess(dt, 2.0)

    def test_huge_value_parses_bounded(self):
        huge = '{"notes":"' + 'z' * 500_000 + '"}'
        t0 = time.time()
        h = _parse_premap_handoff(huge)
        dt = time.time() - t0
        self.assertEqual(len(h.notes), 500_000)  # legitimately large value still coerces
        self.assertLess(dt, 2.0)

    def test_truncated_mid_object_no_raise(self):
        for trunc in (
            '{"relevant_files": ["a.py", "b.py"',
            '```json\n{"notes": "half',
            '{"where_to_change":',
        ):
            h = _parse_premap_handoff(trunc)
            self.assertIsInstance(h, PreMapHandoff)
            self.assertFalse(_handoff_has_content(h))

    def test_brace_bomb_bounded_time_no_raise(self):
        bomb = ('{' * 5000) + ('}' * 5000)
        t0 = time.time()
        h = _parse_premap_handoff(bomb)
        dt = time.time() - t0
        self.assertFalse(_handoff_has_content(h))
        self.assertLess(dt, 2.0)

    def test_json_array_not_object_returns_empty(self):
        # Top-level array: json.loads succeeds but it isn't a dict → empty handoff.
        h = _parse_premap_handoff('```json\n["a.py", "b.py"]\n```')
        self.assertFalse(_handoff_has_content(h))


class TestAssistantTextFromStreamJson(unittest.TestCase):
    """The stream-json text extractor: the lens that lets the #4 handoff actually fire on
    real Claude Code --output-format stream-json output."""

    def _events_to_raw(self, events):
        return '\n'.join(json.dumps(e) for e in events)

    def test_extracts_and_concatenates_assistant_text_ignoring_scaffolding(self):
        events = [
            {'type': 'system', 'subtype': 'init', 'session_id': 's1', 'tools': ['Read']},
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [{'type': 'text', 'text': 'MAP part one.'}],
                },
            },
            # tool_use / tool_result scaffolding must be IGNORED (not type=='text')
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {}}],
                },
            },
            {
                'type': 'user',
                'message': {
                    'role': 'user',
                    'content': [
                        {'type': 'tool_result', 'tool_use_id': 't1', 'content': 'file body'}
                    ],
                },
            },
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [{'type': 'text', 'text': 'MAP part two.'}],
                },
            },
            {'type': 'result', 'subtype': 'success', 'result': 'FINAL RESULT', 'is_error': False},
        ]
        out = _assistant_text_from_stream_json(self._events_to_raw(events))
        self.assertIn('MAP part one.', out)
        self.assertIn('MAP part two.', out)
        self.assertIn('FINAL RESULT', out)  # final top-level result string included
        self.assertNotIn('tool_use', out)  # scaffolding ignored
        self.assertNotIn('tool_result', out)
        self.assertNotIn('file body', out)
        self.assertNotIn('session_id', out)
        # ordering preserved: part one before part two before result
        self.assertLess(out.index('part one'), out.index('part two'))
        self.assertLess(out.index('part two'), out.index('FINAL RESULT'))

    def test_concatenates_multiple_text_items_in_one_event(self):
        events = [
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [
                        {'type': 'text', 'text': 'first'},
                        {'type': 'tool_use', 'name': 'Grep', 'input': {}},
                        {'type': 'text', 'text': 'second'},
                    ],
                },
            }
        ]
        out = _assistant_text_from_stream_json(self._events_to_raw(events))
        self.assertEqual(out, 'first\nsecond')

    def test_fenced_json_inside_assistant_text_is_recovered_unescaped(self):
        """The end-to-end that motivated the extractor: a fenced ```json block lives INSIDE
        an assistant text event. After extraction it must be un-escaped so the #4 regex sees
        a real fence and _parse_premap_handoff fires with content."""
        inner = {
            'relevant_files': ['app/x.py'],
            'where_to_change': 'inside foo()',
            'conventions': ['snake_case'],
            'risks': ['races'],
            'notes': 'lock first',
        }
        text = 'Here is the map.\n\n```json\n' + json.dumps(inner) + '\n```'
        events = [
            {'type': 'system', 'subtype': 'init', 'session_id': 's1'},
            {
                'type': 'assistant',
                'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]},
            },
            {'type': 'result', 'subtype': 'success', 'result': 'done', 'is_error': False},
        ]
        extracted = _assistant_text_from_stream_json(self._events_to_raw(events))
        self.assertIn('```json', extracted)  # fence survived un-escaped
        h = _parse_premap_handoff(extracted)  # the motivating chain
        self.assertTrue(_handoff_has_content(h))
        self.assertEqual(h.relevant_files, ['app/x.py'])
        self.assertEqual(h.where_to_change, 'inside foo()')
        self.assertEqual(h.conventions, ['snake_case'])
        self.assertEqual(h.risks, ['races'])
        self.assertEqual(h.notes, 'lock first')

    def test_garbage_and_empty_return_empty_string_no_raise(self):
        for bad in (
            '',
            '\n\n',
            'not json at all\nstill not json',
            '{half a json',
            'plain prose line\nanother line',
            '   \n  \t  ',
        ):
            self.assertEqual(_assistant_text_from_stream_json(bad), '')

    def test_non_dict_json_lines_ignored(self):
        # Valid JSON but not event dicts: arrays, scalars, strings → all skipped, no raise.
        raw = '\n'.join(['[1,2,3]', '42', '"a bare string"', 'true', 'null'])
        self.assertEqual(_assistant_text_from_stream_json(raw), '')

    def test_mixed_garbage_and_good_lines_keeps_only_text(self):
        raw = '\n'.join(
            [
                'GARBAGE not json',
                json.dumps({'type': 'system', 'subtype': 'init'}),
                '{truncated',
                json.dumps(
                    {
                        'type': 'assistant',
                        'message': {
                            'role': 'assistant',
                            'content': [{'type': 'text', 'text': 'survived'}],
                        },
                    }
                ),
                'more garbage',
            ]
        )
        self.assertEqual(_assistant_text_from_stream_json(raw), 'survived')

    def test_event_with_non_string_text_field_ignored(self):
        # content item is type==text but 'text' is not a str → skipped, no raise.
        events = [
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [
                        {'type': 'text', 'text': {'oops': 'dict'}},
                        {'type': 'text', 'text': 'keep me'},
                    ],
                },
            }
        ]
        out = _assistant_text_from_stream_json(self._events_to_raw(events))
        self.assertEqual(out, 'keep me')

    def test_message_content_not_a_list_ignored(self):
        # Some events carry message.content as a string, not a list → no crash, skipped.
        events = [{'type': 'assistant', 'message': {'role': 'assistant', 'content': 'a string'}}]
        self.assertEqual(_assistant_text_from_stream_json(self._events_to_raw(events)), '')

    def test_result_event_without_message_still_captured(self):
        # The result event has no 'message' key; the elif branch must still grab it.
        raw = json.dumps({'type': 'result', 'subtype': 'success', 'result': 'only result'})
        self.assertEqual(_assistant_text_from_stream_json(raw), 'only result')

    def test_result_event_with_non_string_result_ignored(self):
        raw = json.dumps({'type': 'result', 'result': {'not': 'a string'}})
        self.assertEqual(_assistant_text_from_stream_json(raw), '')


if __name__ == '__main__':
    unittest.main()
