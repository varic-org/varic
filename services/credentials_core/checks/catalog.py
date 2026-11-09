"""The check table: one decorated function per check, ordered by the spec's number.

Adding a check is a `@check(...)` in a `c_*.py` and a fake server in the tests; the engine,
the routes and the panel are all driven by this table. `requires` names checks that must
have PASSED for this one to be asked; anything else skips it with the named reason.
"""

from collections.abc import Callable
from dataclasses import dataclass

from .result import NEEDS_CONNECTION


@dataclass(frozen=True)
class Check:
    id: str
    order: int
    tier: str
    title: str
    run: Callable
    requires: tuple = ('wire',)
    #: The sentence a check skipped for an unmet `requires` shows.
    skip_reason: str = NEEDS_CONNECTION
    #: Varic features that rely on it: C chat · A agents · W workflows · K coding · X extension.
    features: str = ''
    #: The expanded row's explanation (spec §2.4, verbatim); `{window}` / `{min_window}` /
    #: `{wire}` / `{first}` / `{rate}` are filled from the run's facts.
    explain: str = ''
    #: The explanation before any run, for one whose `explain` names the run's facts.
    about: str = ''


REGISTRY = {}


def check(
    id,
    order,
    tier,
    title,
    *,
    requires=('wire',),
    skip_reason=NEEDS_CONNECTION,
    features='',
    explain='',
    about='',
):
    def register(fn):
        REGISTRY[id] = Check(
            id, order, tier, title, fn, tuple(requires), skip_reason, features, explain, about
        )
        return fn

    return register


def ordered():
    return sorted(REGISTRY.values(), key=lambda c: c.order)
