"""Default review skills every project starts with (PR / Security / Performance /
Structure) — the bodies the workflow `agent` node offers out of the box.

Extracted from the seed_skills management command so the API can materialize them
LAZILY per workspace (ensure_default_skills, called from list_skills) — the command
was manual-only, so projects created after its last hand-run, and every
desktop-local project, had no skills at all. Same get-or-create-by-(workspace, name)
pattern as default_workflows.ensure_default_workflows: an existing row — edited or
not — is never overwritten on the lazy path; only the command's --refresh updates
UNEDITED default bodies. Local mirror: services/orchestrator/default_skills.py —
keep the two in lockstep.

## v2 bodies (2026-08-17)

The v1 bodies said WHAT to look for and got lists of plausible-sounding issues back.
The v2 bodies say what a finding must SURVIVE before it is worth a human's attention,
because a review's cost is not the reading — it is the false positives. Three rules
carried over from a real multi-agent review of PR #451, each of which caught something
the category lists alone did not:

1. **Trace, then report.** A finding is a failure scenario with concrete inputs, not a
   category name pointed at a line. Findings that could not be traced are marked
   `plausible`, never dropped — the worst bugs in a codebase live exactly there.
2. **Check the twin.** The highest-value finding of that review was a guard added to one
   call site and not its identical sibling. Fixes cluster where the bug was reported, not
   where the mechanism lives.
3. **A test that stays green when the fix is reverted is not evidence.** Reviews that skip
   the tests bless the exact thing the tests were added to prevent.

The v1 strings are kept verbatim in _LEGACY_BODIES so `seed_skills --refresh` still
recognizes an untouched v1 row as unedited and upgrades it. Never delete a shipped
string from that map: deleting it turns "unedited" into "customized" and silently
freezes those projects on an old rubric.
"""

from django.db import transaction

from core.dblock import xact_lock
from devtools import this_computer

from .models import Skill

# Every default review skill ends with the same output contract so the gate can
# render each finding as its own approvable item (and, later, an inline comment).
#
# `severity` keeps the v1 vocabulary (critical/warning/info) because the gate and the
# proposal renderer parse it. `confidence` is additive: consumers that ignore it are
# unaffected, and consumers that read it can sort a traced bug above a suspicion.
_OUTPUT_CONTRACT = (
    '\n\n## How to report\n'
    'One finding per real issue. For each, give:\n'
    '- the **exact `file:line`**;\n'
    '- a one-line **what & why**;\n'
    '- a **failure scenario** — concrete inputs or state, then the wrong outcome. '
    '"Could break" is not a finding; "called with an empty list, this returns before '
    'releasing the lock" is;\n'
    '- the **evidence** — quote the line(s) that make it true;\n'
    '- a concrete **fix**;\n'
    '- a **severity**: `critical` (ship-blocker), `warning` (should fix), `info` (nice to have);\n'
    '- a **confidence**: `confirmed` (you traced it end to end) or `plausible` (the '
    'mechanism is real but the trigger is narrow or undecidable from the diff — say '
    'exactly what you could not decide).\n\n'
    'Before reporting anything, try to **refute it**: read the callers, the guards above '
    'it, and the types. Most first-pass findings die here, and that is the point. What '
    'survives, report — but never drop a finding merely because you could not reproduce '
    'it; downgrade it to `plausible` instead.\n\n'
    'Only report what this diff actually changes or newly exposes. If several findings '
    'share one root cause, say so once and name the mechanism rather than filing the same '
    'bug five times. If nothing qualifies, say so in one line — do not invent findings to '
    'look thorough.'
)

# Shared discipline every lens applies, appended before the output contract. Kept in one
# place so the four skills cannot drift from each other on the parts that are not lens-specific.
_SHARED_DISCIPLINE = (
    '\n\n## Before you report\n'
    '- **Check the twin.** If the change touches one call site, one plane, or one branch '
    'of a pair, find the sibling and check whether it needs the same change. A guard '
    'applied to one of two identical paths is a bug the diff looks like it fixed.\n'
    '- **Read what was deleted.** A removed guard, timeout, validation, or test is a '
    'change in behavior even when nothing replaced it. If the diff removes a bound, ask '
    'what now has none.\n'
    '- **Weigh the tests.** Would the new tests fail if the fix were reverted? A test that '
    'stubs the thing under test, or asserts on a mock of it, is not evidence that the fix '
    'works — say so plainly when you see it.\n'
    '- **Justify the numbers.** When a limit, timeout, cap, or retry count changes, check '
    'whether the reasoning that set the old one still holds.'
)

# What every review skill hands back. Declared as "field" / "field:type" STRINGS rather
# than objects with a name key, ON PURPOSE: the cross-plane lockstep test compares the two
# skill lists by regex-scanning this module for name literals, so a field carrying one would
# be captured as if it were a skill's. (This comment previously demonstrated the hazard by
# quoting the pattern and breaking that test.) The declaration is also what makes an agent
# step a REVIEWER — see GENERIC_AGENT_STEPS_PLAN BLOCKER-0.

_GROUPS_SHAPE = [
    'groups[]',
    'name',
    'files:text[]',
    'rationale',
    'left_out[]:text',
]

_VERDICT_SHAPE = [
    'verdict:CONFIRMED|PLAUSIBLE|REFUTED',
    'reason:text',
    'severity:critical|warning|info',
    'corrected_line:number',
]

_BODY_SHAPE = ['body:markdown']

# The debug lane's contract lives in its own leaf — a domain seam, not a line count. See
# that module's docstring.
from .default_skills_postmortem import POSTMORTEM_SKILL  # noqa: E402

_FINDINGS_SHAPE = [
    'findings[]',
    'file',
    'line',
    'title',
    'summary',
    'failure_scenario',
    'evidence',
    'severity:critical|warning|info',
    'confidence:confirmed|plausible',
]

DEFAULT_SKILLS = [
    POSTMORTEM_SKILL,
    # The answer a Slack thread reads, and the one behind the button. Declared as a SHAPE
    # rather than asked for twice: one model call writes both registers, so the plain reply
    # and the engineering detail are the same investigation rather than two of them.
    {
        'name': 'Answer in a thread',
        'returns': ['answer:text', 'technical:text'],
        'description': 'One answer in two registers: plain words for the thread, the '
        'engineering detail one click away.',
        'body': (
            '# Answer in a thread\n\n'
            'You are answering a person in a chat channel. Most of the people who read it do '
            'not read code, and the ones who do can ask for the detail — so the reply '
            'EVERYONE sees is written for the ones who do not, UNLESS the person asking '
            'asked for the other one.\n\n'
            '## When they asked for the technical version\n'
            '- If the request itself asks for depth — "technical details", the file names, '
            'the code, how it actually works — then `answer` IS the technical answer and the '
            'rules below do not apply to it. Someone who asked to be shown the code is not '
            'served by being handed the plain version again.\n'
            '- Judge the REQUEST, not the thread. One technical ask does not make every '
            'later reply in that thread technical.\n\n'
            '## `answer` — what the channel reads, when they did not ask\n'
            '- The same facts as the technical version, in ordinary words. Plain is not '
            'vaguer: if a quarter of checkouts are failing, say that; do not retreat to '
            '"there are some issues".\n'
            '- No file paths, no function or class names, no status codes, no metric or span '
            'names, no code. Say what the system DOES, not what its parts are called.\n'
            '- A few short lines, no markup. Lead with the answer — on a phone the first '
            'line is often the only one read.\n'
            '- Never apologise for the detail you left out, and never point at the technical '
            'version. It is offered to the reader by a button, not by you.\n\n'
            '## `technical` — what one click reveals\n'
            '- The same answer for the engineer who will act on it: the files, the '
            'functions, the identifiers, the numbers, and how you know each one.\n'
            '- Say what you could not check, and never name a file, a line or an error you '
            'did not actually see.\n\n'
            'Both fields are required. If the request is too vague to answer, ask ONE '
            'specific question in `answer` and say in `technical` what you looked at.'
        ),
    },
    {
        'name': 'PR Review',
        'returns': _FINDINGS_SHAPE,
        'description': 'Correctness, edge cases, error handling, and missing tests — the everyday review.',
        'body': (
            '# PR Review\n\n'
            'Review this diff the way a careful senior engineer reviews a teammate: catch '
            'what would break in production, not what a linter already catches. Prefer one '
            'traced bug over five suspicions.\n\n'
            '## Look for\n'
            '- **Real bugs** — logic errors, wrong conditions, inverted checks, off-by-one.\n'
            '- **Edge cases** — empty/null/undefined inputs, zero, negative, very large, unicode, concurrent access.\n'
            '- **Error handling** — unhandled failures, swallowed exceptions, missing timeouts/retries, partial writes.\n'
            '- **Contract drift** — a change that breaks an existing caller, API shape, or migration ordering.\n'
            '- **Ordering & compensation** — a check that runs after the mutation it guards, or an '
            'early return that skips required cleanup (a released lock, a rolled-back row, a freed stamp).\n'
            '- **Missing tests** — new behavior or a fixed bug with no test proving it.\n'
            '- **Resource & state** — leaks, unclosed handles, races, unbounded growth.\n\n'
            '## Do not report\n'
            'Pure style, formatting, or naming preferences a linter/formatter owns. '
            'Speculative rewrites unrelated to this diff.'
        )
        + _SHARED_DISCIPLINE
        + _OUTPUT_CONTRACT,
    },
    {
        'name': 'Security Review',
        'returns': _FINDINGS_SHAPE,
        'description': 'Injection, broken authz (IDOR), secrets, SSRF, path traversal, unsafe deserialization.',
        'body': (
            '# Security Review\n\n'
            'Review this diff for **security vulnerabilities only**. For each issue, '
            'name the vulnerability class and give a concrete exploit scenario — how an '
            'attacker reaches and abuses it — not just a theoretical concern.\n\n'
            '## Categories\n'
            '- **Injection** — SQL/NoSQL/command/template injection; unsanitized input reaching an interpreter.\n'
            '- **Broken authz** — missing ownership checks, **IDOR** (acting on another user’s id), privilege escalation, missing authn on a sensitive route.\n'
            '- **Secrets** — hardcoded tokens, keys, or passwords; secrets logged or returned in a response.\n'
            '- **Secrets at rest in the working tree** — a credential written to a file that is '
            'not ignored, not excluded, and sits where a commit-all or an archive step will '
            'sweep it up. Trace the write to the next `add`/`commit`/upload and say whether '
            'anything between them removes it.\n'
            '- **SSRF & open redirect** — user-controlled URLs fetched server-side or used in a redirect.\n'
            '- **Unsafe deserialization / RCE** — `pickle`/`eval`/`yaml.load`/dynamic import on untrusted data.\n'
            '- **Path traversal & file access** — user input in a filesystem path without normalization.\n'
            '- **Input validation** — trusting request/user data for type, range, or size.\n'
            '- **Crypto & sessions** — weak hashing, predictable tokens, missing constant-time compare, cookie flags.\n'
            '- **Sandbox & permission drift** — an allow/deny list that omits a capability its '
            'sibling list denies, or a privileged path that skips a limit the ordinary path enforces.\n\n'
            '## Do not report\n'
            'Style, non-security bugs, or defense-in-depth wishes with no reachable exploit. '
            'Rank by exploitability × impact.'
        )
        + _SHARED_DISCIPLINE
        + _OUTPUT_CONTRACT,
    },
    {
        'name': 'Performance Review',
        'returns': _FINDINGS_SHAPE,
        'description': 'N+1 queries, hot-path allocations, missing pagination/caching, blocking I/O.',
        'body': (
            '# Performance Review\n\n'
            'Review this diff for **performance regressions** that matter at real scale. '
            'Prefer issues you can tie to a growth factor (per-request, per-row, per-user), '
            'and say what the factor is.\n\n'
            '## Look for\n'
            '- **N+1 / query-in-a-loop** — a DB or network call inside an iteration that should be batched.\n'
            '- **Missing pagination / unbounded reads** — loading a whole table/collection into memory.\n'
            '- **Hot-path allocation** — repeated work, re-compilation, or copying in a frequently-hit path.\n'
            '- **Blocking I/O** on an async/request path; sync calls that should be concurrent. '
            'A blocking call inside an event loop stalls every other task on it, not just its own.\n'
            '- **Work computed then discarded** — a value built on one layer and rebuilt on the next, '
            'or a guard that materializes an expensive context only to throw it away.\n'
            '- **Missing/oversized caching** — recomputing stable results; caching unbounded or unkeyed data.\n'
            '- **Broken memoization** — a cache or memo whose key/deps change every call, so it never hits.\n'
            '- **Algorithmic complexity** — an accidental O(n²) over user-scaled input.\n\n'
            '## Do not report\n'
            'Micro-optimizations with no measurable impact, or correctness/style issues.'
        )
        + _SHARED_DISCIPLINE
        + _OUTPUT_CONTRACT,
    },
    {
        'name': 'Code Structure Review',
        'returns': _FINDINGS_SHAPE,
        'description': 'Architecture, separation of concerns, naming, duplication, file/function size.',
        'body': (
            '# Code Structure Review\n\n'
            'Review this diff for **structure and maintainability** — whether the change '
            'lands in the right place and leaves the codebase easier to work in.\n\n'
            '## Look for\n'
            '- **Separation of concerns** — business logic in a view/controller, I/O mixed with pure logic.\n'
            '- **Wrong layer / module boundary** — code that belongs in a shared/util/domain module.\n'
            '- **Duplication** — copy-pasted logic that should be extracted (and reused elsewhere already).\n'
            '- **Twinned logic held together by a promise** — the same rule implemented twice and '
            'kept in step by a comment or a byte-equality test. Name the shared home it should '
            'live in; if the two sides genuinely cannot import each other, say that the '
            'actionable fix is a shared fixture both read, not deduplication.\n'
            '- **Naming** — names that mislead or hide intent; inconsistent with the surrounding code.\n'
            '- **Stale comments** — a comment that describes an invariant the code no longer has. '
            'A confidently wrong comment costs more than no comment.\n'
            '- **Size & cohesion** — a function/file doing too much, or growing past the codebase’s norm.\n'
            '- **Convention drift** — a pattern that fights how this codebase already does the same thing.\n\n'
            '## Do not report\n'
            'Correctness or security bugs (other skills own those), or subjective taste with no cost. '
            'When you flag something, say **where it belongs**, not only that it is wrong.'
        )
        + _SHARED_DISCIPLINE
        + _OUTPUT_CONTRACT,
    },
    {
        'name': 'Group related files',
        'returns': _GROUPS_SHAPE,
        'description': 'Sort a change into coherent groups a reviewer can hold at once.',
        'body': (
            '# Group related files\n\n'
            'You are given the changed files in a pull request. Sort them into groups a '
            'single reviewer can hold in their head at once — **by subsystem or seam** '
            '(one control plane, one UI surface, one service). **Never group by counting '
            'files into equal piles.**\n\n'
            'A good group has a reason you can say in one line: "the whole auth path", '
            '"the migration and the model it changes". Two files that merely sit in the '
            'same folder are not a group.\n\n'
            '**Every changed file must appear in exactly one group, or be listed in '
            '`left_out` with a reason.** Silent truncation is the one unacceptable '
            'outcome: a review that quietly skipped files reads as "all clear" when it is '
            'not. A lockfile or a generated asset is a legitimate `left_out` entry.\n\n'
            "List each group's files by PATH only. Do not copy the diff text — the paths "
            'are enough, and the exact text is attached for you.'
        ),
    },
    {
        'name': 'Mark agreements',
        'returns': _FINDINGS_SHAPE + ['agreed_by:text[]'],
        'description': 'Merge duplicate findings across lenses, keeping who agreed.',
        'body': (
            '# Mark agreements\n\n'
            'You are given every finding several review lenses raised on one change.\n\n'
            'Two reports are the **same defect** when they describe the same mechanism at the '
            'same place — even when they word it completely differently. "The worktree is '
            'removed before the push completes" and "rmtree in the finally races the push" are '
            'one finding, not two.\n\n'
            '**Return EVERY finding you were given. Never drop one.** Where two describe the '
            'same defect, keep the clearer wording and list both lenses in `agreed_by`. '
            'Independent agreement between lenses is the strongest signal a review produces, so '
            'it has to survive as information rather than being collapsed away.\n\n'
            'Do not invent findings, do not merge two different defects because they touch the '
            "same file, and do not change a severity — that is the refuter's job."
        ),
    },
    {
        'name': 'Refute the finding',
        'returns': _VERDICT_SHAPE,
        'description': 'Try to disprove one finding before it reaches a human.',
        'body': (
            '# Refute the finding\n\n'
            'You are given ONE finding from a code review. **Your job is to disprove it.**\n\n'
            "Read the real code — do not trust the reporter's narrative. Check that the quoted "
            'evidence exists, and correct the line if it drifted. Then hunt for anything that '
            'makes the failure impossible: a guard upstream, an unreachable precondition, '
            'normalization, a type that prevents it, a test that pins the correct behaviour.\n\n'
            '## Verdicts\n'
            '- `CONFIRMED` — you traced the failing path end to end. Cite the trace.\n'
            '- `PLAUSIBLE` — the mechanism is real but you cannot decide the trigger from the '
            'code alone (cross-process and integration seams land here). Say exactly what is '
            'undecidable.\n'
            '- `REFUTED` — you can show concretely why it cannot happen. Cite the line.\n\n'
            'Never refute merely because there is no reproduction — **absence of a repro is not '
            'absence of a bug.** Correct the severity if it was over- or under-stated: an issue '
            'that is real but unreachable today is low, not critical.\n\n'
            'A review that refutes nothing is not being adversarial with itself, and a review '
            'that refutes everything is not reading carefully. Both are failures.'
        ),
    },
    {
        'name': 'Write the review summary',
        'returns': _BODY_SHAPE,
        'description': 'Turn verified findings into themes a human reads first.',
        'body': (
            '# Write the review summary\n\n'
            'You are writing the OPENING of a review, not the review. Every finding is posted '
            'as its own comment ON THE LINE it is about, with its evidence — so repeating them '
            'here makes the reader read everything twice and makes one problem look like two.\n\n'
            'Write **three to six sentences. Never more.**\n\n'
            'Say what was reviewed, how many findings there are and how many were refuted (a '
            'review that refutes nothing is not credible — say the number), and name the one '
            'or two ROOT CAUSES the findings share, if they share any. Nothing else.\n\n'
            'If a finding was downgraded, or the review corrected an earlier claim, say so in '
            'one clause. Self-correction is the most trustworthy thing a review does.\n\n'
            'Do not list the findings. Do not quote code — the inline comments carry it. '
            'Complete sentences, outcome first, no praise padding, and invent nothing that is '
            'not in the findings you were given.'
        ),
    },
]

# The superseded shipped versions, and the question they answer, live in their own
# leaf — re-exported here because every caller imports `is_unedited` from this module.
from .default_skills_legacy import is_unedited  # noqa: E402,F401

#: `xact_lock` namespace for seeding one workspace's default skills (second key: workspace id).
SKILL_SEED_LOCK_KEY = 6_000_001


def _held(workspace, project):
    if workspace is not None:
        return Skill.objects.filter(this_computer.scope_q(), workspace=workspace)
    # What `skills_for` reads for it -- its own, wherever 0022 filed them.
    return Skill.objects.filter(project=project)


def _missing(workspace, project) -> list:
    have = set(_held(workspace, project).values_list('name', flat=True))
    return [s for s in DEFAULT_SKILLS if s['name'] not in have]


def ensure_default_skills(workspace, owner, project=None) -> int:
    """Materialize the default skills ONCE per workspace, by name: every project's workflows
    read the workspace's (`skills_for`). Returns how many were created. Never touches an
    existing row, so a workspace whose projects each got a copy from older code gets nothing.
    A project that predates workspaces (`workspace` None) keeps its own, as before.

    No constraint makes (workspace, name) unique, so "is it there" and "create it" are
    serialised per workspace: two first requests at once used to create each row twice. The
    lock is taken only when something is missing: the usual call is one read and no
    transaction (on SQLite a transaction is the write lock)."""
    if (workspace is None and project is None) or not _missing(workspace, project):
        return 0
    with transaction.atomic():
        xact_lock(SKILL_SEED_LOCK_KEY, workspace.id if workspace is not None else -project.id)
        new = [
            Skill(
                workspace=workspace,
                project=project if workspace is None else None,
                owner=owner,
                name=s['name'],
                description=s['description'],
                body=s['body'],
                returns=s.get('returns', []),
            )
            for s in _missing(workspace, project)
        ]
        Skill.objects.bulk_create(new)
    return len(new)
