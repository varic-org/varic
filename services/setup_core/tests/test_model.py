"""The three dataclasses that survived, and the properties the executor depends on.

`SetupRecipe`, `Requirement` and `Verified` were deleted on 2026-09-20 with the v1 planner --
they described a JSON recipe file nothing writes any more. `Step`, `Predicate` and `Capture` are
still the shape a plan is parsed into and the shape the cage entrypoint runs, so what mattered
about them still matters: they round-trip losslessly, they tolerate a document written by an
older or newer writer, and a step names the env it needs without ever holding a value.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_model -v
"""

from __future__ import annotations

import json
import unittest

from setup_core.model import Capture, Predicate, Step
from setup_core.vocab import HTTP_OK, SERVICE


class RoundTripTest(unittest.TestCase):
    """A plan crosses a process boundary as JSON -- into the cage, and back out."""

    def test_a_step_round_trips_losslessly(self):
        step = Step(id='install', argv=['npm', 'ci'], because='package-lock.json')
        back = Step.from_dict(json.loads(json.dumps(step.to_dict())))
        self.assertEqual(back.to_dict(), step.to_dict())

    def test_a_predicate_round_trips_losslessly(self):
        pred = Predicate(kind=HTTP_OK, url='http://localhost:3000/', contains='acme')
        back = Predicate.from_dict(json.loads(json.dumps(pred.to_dict())))
        self.assertEqual(back.to_dict(), pred.to_dict())

    def test_from_dict_tolerates_an_empty_document(self):
        self.assertEqual(Step.from_dict({}).argv, [])
        self.assertIsNotNone(Predicate.from_dict({}))

    def test_from_dict_tolerates_nulls(self):
        step = Step.from_dict({'id': 'a', 'argv': None, 'because': None, 'env_names': None})
        self.assertEqual(step.argv, [])
        self.assertEqual(step.env_names, [])

    def test_an_older_reader_ignores_an_unknown_field(self):
        # A newer writer must not break an older reader: the alternative is a version check
        # on every field, which nobody maintains.
        step = Step.from_dict({'id': 'a', 'argv': ['true'], 'invented_later': {'x': 1}})
        self.assertEqual(step.argv, ['true'])


class SecretTest(unittest.TestCase):
    def test_a_step_names_env_it_needs_and_holds_no_values(self):
        # The whole feature's rule, at the smallest scale it can be stated: a NAME, never a
        # value. `store.offending_commands` is the guard; this is the shape that makes it
        # possible to hold.
        step = Step(id='a', argv=['npm', 'start'], env_names=['DATABASE_URL'], because='x')
        self.assertEqual(step.env_names, ['DATABASE_URL'])
        self.assertNotIn('=', ''.join(step.env_names))


class StepTest(unittest.TestCase):
    def test_a_service_step_round_trips_its_readiness(self):
        step = Step(
            id='dev',
            kind=SERVICE,
            argv=['npm', 'run', 'dev'],
            readiness=Predicate(kind=HTTP_OK, url='http://localhost:3000/', contains='acme'),
            because='package.json scripts.dev',
        )
        back = Step.from_dict(json.loads(json.dumps(step.to_dict())))
        self.assertEqual(back.kind, SERVICE)
        self.assertEqual(back.readiness.contains, 'acme')

    def test_a_step_with_no_predicate_round_trips_as_none(self):
        step = Step(id='a', argv=['true'], because='x')
        self.assertIsNone(Step.from_dict(json.loads(json.dumps(step.to_dict()))).predicate)

    def test_a_capture_round_trips(self):
        # The pattern a dev server's real URL is lifted out with. It has to survive the trip
        # into the cage, or `${app_url}` can never be filled in there.
        step = Step(
            id='dev',
            kind=SERVICE,
            argv=['npm', 'run', 'dev'],
            capture=Capture(var='app_url', regex=r'(https?://localhost:\d+)'),
            because='x',
        )
        back = Step.from_dict(json.loads(json.dumps(step.to_dict())))
        self.assertEqual(back.capture.var, 'app_url')
        self.assertIn('localhost', back.capture.regex)


if __name__ == '__main__':
    unittest.main()
