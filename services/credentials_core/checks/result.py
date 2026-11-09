"""The shape every check answers in. A LEAF: nothing else from the family is imported here."""

from dataclasses import dataclass, field

PASSED = 'passed'
FAILED = 'failed'
UNSUPPORTED = 'unsupported'
INCONCLUSIVE = 'inconclusive'
SKIPPED = 'skipped'

REQUIRED = 'required'
RECOMMENDED = 'recommended'
OPTIONAL = 'optional'

#: Why a check was not asked (spec §7, copy verbatim).
TIME_RAN_OUT = 'Time ran out'
STOPPED = 'Stopped'
NEEDS_CONNECTION = 'Needs a working connection'
NEEDS_STREAMING = 'Needs streaming'

#: The sentences the per-request outcomes share.
NO_ANSWER_IN_TIME = 'Your server did not answer in time.'
SERVER_ERROR = 'Your server answered HTTP {code}.'
NOT_A_REPLY = 'Your server answered, but not with a model reply.'
UNREACHED = 'Could not reach your server for this check.'
OUT_OF_ROOM = 'The model used its whole output budget without answering.'
CHECK_BROKE = 'This check could not run — a fault in Varic, not your server. Test again.'


@dataclass
class Result:
    id: str
    status: str
    reason: str = ''
    #: n/3 checks: how many cases passed, of how many.
    passed: int | None = None
    total: int | None = None
    cases: list = field(default_factory=list)
    #: One entry per request: `{label, sent, got, status, ms, first_ms}`, already redacted.
    requests: list = field(default_factory=list)
    note: str = ''
    #: What later checks and the legacy projection read; never sent to a browser.
    facts: dict = field(default_factory=dict)

    def row(self):
        return {
            'id': self.id,
            'status': self.status,
            'reason': self.reason,
            'passed': self.passed,
            'total': self.total,
            'cases': list(self.cases),
            'requests': list(self.requests),
            'note': self.note,
        }


def tally(check_id, cases, requests, facts=None):
    """An n/3 check's status from its cases: `(status, note)` each, status per case being
    PASSED / FAILED / INCONCLUSIVE. 3/3 passes; 2/3 passes, shown "2/3" (a warning); ≤1/3
    with any failure fails, even when the rest timed out (F15); timeouts alone, or two
    passes and a timeout, are inconclusive."""
    passed = sum(1 for s, _ in cases if s == PASSED)
    failed = sum(1 for s, _ in cases if s == FAILED)
    unsure = len(cases) - passed - failed
    if failed and passed <= len(cases) // 3:
        status = FAILED
    elif failed >= 2:
        status = FAILED
    elif unsure:
        status = INCONCLUSIVE
    else:
        status = PASSED
    reason = next((n for s, n in cases if s != PASSED), '')
    return Result(
        check_id,
        status,
        reason,
        passed=passed,
        total=len(cases),
        cases=[{'ok': s == PASSED if s != INCONCLUSIVE else None, 'note': n} for s, n in cases],
        requests=requests,
        facts=facts or {},
    )
