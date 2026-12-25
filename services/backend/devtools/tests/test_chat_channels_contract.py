"""The chat-channel registry's contract: every row is whole, an unknown capability is False, and
generic agent code never branches on a channel id."""

import ast
import dataclasses
from importlib import import_module
from pathlib import Path

from django.test import SimpleTestCase

from devtools import agents_triggers, chat_channels
from devtools.models import AgentEvent

DEVTOOLS = Path(chat_channels.__file__).parent
IDS = {'slack', 'teams'}
#: Shrink-only: generic modules that still compare against a channel id.
ALLOWED = frozenset()


def _provider(path: Path) -> bool:
    return any(path.name.startswith(f'agents_{i}') for i in IDS)


def _names_an_id(node) -> bool:
    if isinstance(node, ast.Constant):
        return node.value in IDS or (
            isinstance(node.value, str) and any(node.value.startswith(f'{i}_') for i in IDS)
        )
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_names_an_id(e) for e in node.elts)
    return isinstance(node, ast.Attribute) and node.attr.lower() in IDS


class RegistryContract(SimpleTestCase):
    def test_every_row_has_every_callable(self):
        for cid, row in chat_channels.registry().items():
            self.assertEqual(row.id, cid)
            for f in dataclasses.fields(row):
                value = getattr(row, f.name)
                if f.type == 'Callable':
                    self.assertTrue(callable(value), f'{cid}.{f.name}')
            self.assertEqual(bool(row.tool), row.tool_prefix.endswith('_'), cid)
            self.assertIsInstance(row.capabilities, frozenset)

    def test_an_unknown_capability_is_false(self):
        for cid, row in chat_channels.registry().items():
            self.assertFalse(row.can('no-such-capability'))
            self.assertFalse(chat_channels.can(cid, 'no-such-capability'))
        self.assertFalse(chat_channels.can('no-such-channel', 'read'))

    def test_every_id_is_an_event_source(self):
        for cid in chat_channels.registry():
            self.assertIn(cid, AgentEvent.Source.values)

    def test_every_channel_module_is_registered(self):
        rows = list(chat_channels.registry().values())
        modules = sorted(DEVTOOLS.glob('agents_*_channel.py'))
        self.assertEqual(len(modules), len(rows))
        for path in modules:
            self.assertIn(import_module(f'devtools.{path.stem}').CHANNEL, rows, path.name)

    def test_every_trigger_kind_is_a_trigger_kind(self):
        for cid, row in chat_channels.registry().items():
            self.assertTrue(row.name, cid)
            self.assertLessEqual(set(row.trigger_kinds), set(agents_triggers.KINDS), cid)

    def test_tool_prefixes_do_not_overlap(self):
        prefixes = [r.tool_prefix for r in chat_channels.registry().values() if r.tool]
        for p in prefixes:
            self.assertEqual([q for q in prefixes if q.startswith(p) or p.startswith(q)], [p])


def _generic_modules():
    paths = [DEVTOOLS / 'agents.py', DEVTOOLS / 'agent_usage.py', *DEVTOOLS.glob('agents_*.py'),
             *DEVTOOLS.glob('tasks/*.py')]  # fmt: skip
    return sorted(p for p in paths if not _provider(p))


def _branches_on_an_id(node) -> bool:
    if isinstance(node, ast.Compare):
        return any(_names_an_id(n) for n in (node.left, *node.comparators))
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ('startswith', 'endswith')
        and any(_names_an_id(a) for a in node.args)
    )


class NobodyBranchesOnAChannelId(SimpleTestCase):
    def test_no_generic_agent_module_compares_against_a_channel_id(self):
        found = set()
        for path in _generic_modules():
            if any(_branches_on_an_id(n) for n in ast.walk(ast.parse(path.read_text()))):
                found.add(str(path.relative_to(DEVTOOLS)))
        self.assertEqual(found - ALLOWED, set(), 'ask chat_channels instead')
        self.assertEqual(ALLOWED - found, set(), 'fixed: take it off ALLOWED')
