"""A ticket whose review could not run: the review half of `e2e_desktop_backend.py`.

The worker is the stub `claude`. Asked to review (the prompt carries the reviewer's
`<<<ISSUES>>>` protocol) with E2E_REVIEW_REFUSED set, it answers the way the real CLI does
on a dead sign-in: exit 0, and the refusal as its answer.

  Refused   the review model refuses -> the runner logs "proceeding UNVERIFIED" -> the
            ticket is still done, and its row says why it was not reviewed; its
            workstream counts it done and counts it not reviewed.
  Absent    the runner has no reviewer persona (switched off here; a bundle without the
            files reads the same) -> one loud log line, the same fact on the ticket.
"""

import e2e_desktop_scan as scan
import e2e_desktop_stop as stopping
import e2e_kit as base

REFUSAL = 'Invalid API key · Please run /login'

# Spliced into the stub worker ahead of its commit: a review that is refused changes nothing.
STUB_REFUSED = (
    'if [ -n "${E2E_REVIEW_REFUSED:-}" ]; then case " $* " in *"<<<ISSUES>>>"*)\n'
    '  echo \'{"type":"assistant","message":{"content":[{"type":"text","text":"'
    + REFUSAL
    + '"}]}}\'\n'
    '  echo \'{"type":"result","total_cost_usd":0.0,"num_turns":1}\'\n'
    '  exit 0;;\n'
    'esac; fi\n'
)


def _run_to_end(api, pid, start_runner, db, budget, stream_id, what, extra):
    s, ticket = api.call(
        'POST',
        f'/tickets/?project_id={pid}',
        {
            'type': 'feature',
            'prerequisites': [],
            'what_to_do': what,
            'acceptance_criteria': ['HELLO_E2E.txt exists'],
            'notes': '',
            'stream_id': stream_id,
        },
    )
    tid = ticket['id'] if s == 200 else ''
    s, _ = api.call('POST', f'/tickets/{tid}/run/?project_id={pid}')
    runner = start_runner(extra)
    stopping._until(
        lambda: stopping._row(api, pid, tid).get('status') in ('done', 'blocked'), budget
    )
    # The ticket reads done before its job is reported; the run holds the lane until then.
    stopping._until(lambda: not stopping._sql(db, stopping._LIVE_RUNS), 15)
    return tid, stopping._row(api, pid, tid), scan.stop(runner)


def journey(api, pid, start_runner, db, budget, reviewed_tid):
    print('\n== A review that could not run ==')
    row = stopping._row(api, pid, reviewed_tid)
    base.check(
        'a ticket whose review ran says nothing about its review',
        row.get('status') == 'done' and row.get('review_note') == '',
        f'{row.get("status")} {row.get("review_note")!r}',
    )
    s, stream = api.call('POST', f'/streams/?project_id={pid}', {'name': 'Reviewed or not'})
    base.check('POST /streams/ -> a workstream', s == 200, f'{s} {stream}')
    sid = stream.get('id') if s == 200 else None

    tid, row, out = _run_to_end(
        api, pid, start_runner, db, budget, sid, 'add a hello file', {'E2E_REVIEW_REFUSED': '1'}
    )
    note = row.get('review_note') or ''
    base.check(
        'the review model refused: the ticket is still done',
        row.get('status') == 'done',
        f'{row.get("status")} last_run_note={row.get("last_run_note")!r}',
    )
    base.check(
        'and its row says it was not reviewed, and why, without the reply',
        'credential failure instead of a review' in note and REFUSAL not in note,
        repr(note),
    )
    base.check(
        'the runner said so in its log',
        'Bughunter review: failed' in out and f'on {tid} — proceeding UNVERIFIED.' in out,
    )
    if row.get('status') != 'done' or not note:
        print('\n'.join(out.splitlines()[-40:]))

    tid2, row2, out2 = _run_to_end(
        api, pid, start_runner, db, budget, sid, 'add a hello file again', {'VARIC_PERSONAS': '0'}
    )
    base.check(
        'no reviewer on the runner: the ticket is done and says no review ran',
        row2.get('status') == 'done'
        and 'switched off on this runner' in (row2.get('review_note') or ''),
        f'{row2.get("status")} {row2.get("review_note")!r}',
    )
    base.check(
        'and the runner said so once for the ticket, loudly',
        f'Bughunter review: SKIPPED on {tid2} (' in out2 and 'proceeding UNVERIFIED' in out2,
    )
    s, streams = api.call('GET', f'/streams/?project_id={pid}')
    mine = next((x for x in streams if x['id'] == sid), {}) if s == 200 else {}
    base.check(
        'the workstream counts both done, and both not reviewed',
        (mine.get('done_count'), mine.get('ticket_count'), mine.get('unreviewed_count'))
        == (2, 2, 2),
        f'{s} {mine}',
    )
