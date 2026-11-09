"""setup_core — how a project runs, as data, and the code that runs it.

A sibling of `preview_core`, not a part of it: `preview_core.recipe` is derived on scan,
disposable and executed unattended, and its own docstring rules out an executor framework.
This package is the other thing — the classifier, the predicates and the executor that run a
project's own commands with a human in the loop.

Nothing here imports anything outside the stdlib. That is enforced by `test_oneway.py`.
"""

from __future__ import annotations

from setup_core.model import Capture, Predicate, Step
from setup_core.vocab import CLASSIFIER_VERSION

__all__ = [
    'CLASSIFIER_VERSION',
    'Capture',
    'Predicate',
    'Step',
]
