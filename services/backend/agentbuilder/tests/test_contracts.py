"""Tests for the node interface + {{ ref }} binding evaluator (Seam 2).

The binding rules are the contract the whole platform leans on, so they are
pinned hard: type preservation for a whole-string ref, string splicing for
embedded refs, recursion through dicts/lists, and loud failure on bad refs.
Pure unit tests — no Django, no DB.
"""

import unittest

from agentbuilder.contracts import (
    BindingError,
    NodeContext,
    NodeExecutor,
    NodeSpec,
    Port,
    resolve_binding,
    resolve_field_path,
)

CONTEXT = {
    'trigger': {
        'pr': {'number': 42, 'title': 'Fix XSS', 'labels': ['bug', 'urgent']},
        'via': 'cli',
    },
    'n2': {'verdict': 'changes_requested', 'comments': [{'path': 'a.py'}]},
}


class FieldPathTests(unittest.TestCase):
    def test_walks_nested_mappings(self):
        self.assertEqual(resolve_field_path('trigger.pr.number', CONTEXT), 42)
        self.assertEqual(resolve_field_path('n2.verdict', CONTEXT), 'changes_requested')

    def test_indexes_into_lists(self):
        self.assertEqual(resolve_field_path('trigger.pr.labels.0', CONTEXT), 'bug')
        self.assertEqual(resolve_field_path('n2.comments.0.path', CONTEXT), 'a.py')

    def test_unknown_root_raises(self):
        with self.assertRaises(BindingError):
            resolve_field_path('nope.x', CONTEXT)

    def test_missing_field_raises(self):
        with self.assertRaises(BindingError):
            resolve_field_path('trigger.pr.missing', CONTEXT)

    def test_indexing_into_scalar_raises(self):
        with self.assertRaises(BindingError):
            resolve_field_path('trigger.via.x', CONTEXT)

    def test_bad_list_index_raises(self):
        with self.assertRaises(BindingError):
            resolve_field_path('trigger.pr.labels.9', CONTEXT)


class ResolveBindingTests(unittest.TestCase):
    def test_whole_string_ref_preserves_type(self):
        # int stays int, not "42"
        self.assertEqual(resolve_binding('{{ trigger.pr.number }}', CONTEXT), 42)
        # dict stays dict
        self.assertEqual(
            resolve_binding('{{ trigger.pr }}', CONTEXT),
            CONTEXT['trigger']['pr'],
        )
        # list stays list
        self.assertEqual(resolve_binding('{{ trigger.pr.labels }}', CONTEXT), ['bug', 'urgent'])

    def test_embedded_ref_does_string_substitution(self):
        self.assertEqual(
            resolve_binding('PR {{ trigger.pr.number }} failed', CONTEXT),
            'PR 42 failed',
        )

    def test_multiple_embedded_refs(self):
        self.assertEqual(
            resolve_binding('{{ trigger.via }}:{{ trigger.pr.number }}', CONTEXT),
            'cli:42',
        )

    def test_whitespace_in_ref_is_tolerated(self):
        self.assertEqual(resolve_binding('{{trigger.pr.number}}', CONTEXT), 42)

    def test_plain_string_passes_through(self):
        self.assertEqual(resolve_binding('just text', CONTEXT), 'just text')

    def test_recurses_into_dicts_and_lists(self):
        config = {
            'prompt': 'Review {{ trigger.pr.title }}',
            'pr': '{{ trigger.pr }}',
            'tags': ['{{ trigger.pr.labels.0 }}', 'static'],
            'limit': 5,
        }
        out = resolve_binding(config, CONTEXT)
        self.assertEqual(out['prompt'], 'Review Fix XSS')
        self.assertEqual(out['pr'], CONTEXT['trigger']['pr'])
        self.assertEqual(out['tags'], ['bug', 'static'])
        self.assertEqual(out['limit'], 5)

    def test_non_string_leaves_unchanged(self):
        self.assertEqual(resolve_binding(7, CONTEXT), 7)
        self.assertIsNone(resolve_binding(None, CONTEXT))
        self.assertEqual(resolve_binding(True, CONTEXT), True)

    def test_bad_ref_propagates(self):
        with self.assertRaises(BindingError):
            resolve_binding('{{ ghost.x }}', CONTEXT)


class NodeContractTests(unittest.TestCase):
    def test_context_trace_is_append_only_copy(self):
        ctx = NodeContext(node_id='n1', node_type='llm', config={}, inputs={})
        ctx.emit({'kind': 'model_turn', 'tokens': 10})
        self.assertEqual(len(ctx.trace), 1)
        # `trace` returns a copy — mutating it doesn't corrupt the node's record.
        ctx.trace.append({'kind': 'bogus'})
        self.assertEqual(len(ctx.trace), 1)

    def test_executor_protocol_is_structural(self):
        class Echo:
            spec = NodeSpec(type='echo', inputs=(Port('text'),), outputs=(Port('text'),))

            def run(self, ctx):
                return {'text': ctx.config.get('text')}

        self.assertIsInstance(Echo(), NodeExecutor)

        class NotANode:
            pass

        self.assertNotIsInstance(NotANode(), NodeExecutor)


if __name__ == '__main__':
    unittest.main()
