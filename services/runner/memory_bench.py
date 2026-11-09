"""ReasoningBank write-side bench (Slice 6, docs/private/QM_SLICE_6_MEMORY_BENCH.md).

Measures LESSON QUALITY: replay a corpus of finished-ticket fixtures through the
runner's real capture path (_distill_lessons — the same function, not a
reimplementation) and have a pinned cheap judge score the resulting lesson set
on three axes ported from yc-software/qm src/memory/bench.ts (MIT; entry in
docs/THIRD_PARTY_NOTICES.md):

    signalToNoise            durable reusable lessons vs ticket-specific restatements
    staleness                superseded facts reflected at their latest state
    inferenceVsObservation   observed vs speculation dressed up as fact

What this does NOT measure (§4 of the slice doc): downstream effect on ticket
outcomes — that's the separate on-vs-off A/B. And the decay/retire ablation is
OWED, not included: decay lives in the backend store; simulating it here would
bench the simulation, not the system.

Configs compared:
    deterministic-only       BLOCKED reasons + review findings, no model call
    deterministic+distilled  today's shadow-mode write path

Usage (spends model calls — an eval you run when deciding, NEVER in preflight):
    python3 -m runner.memory_bench --live [--model <id>]
Dry mechanics run (no judge, prints the lesson sets; used by tests):
    python3 -m runner.memory_bench
"""

import argparse
import glob
import json
import os
import re
import sys

try:
    from . import model_catalog_gen as _catalog
except ImportError:
    import model_catalog_gen as _catalog

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'memory_bench_fixtures')

# Ported near-verbatim from qm bench.ts JUDGE_PROMPT (MIT), re-aimed at
# engineering lessons instead of a personal-facts notebook. The line that
# matters most survives: an EMPTY lesson set is not automatically bad.
JUDGE_PROMPT = '\n'.join(
    [
        "You judge the quality of an agent's long-term LESSON BANK distilled from",
        'finished engineering tickets on one project. You are given the tickets',
        '(title, outcome, files, notes, review findings) and the lesson set the',
        'capture strategy wrote. Score the LESSON SET on three axes, each an integer',
        '0-10 (10 = best):',
        '- signalToNoise: durable, reusable engineering lessons (conventions, traps,',
        '  verified project facts) vs ticket-specific restatements, filler,',
        '  duplicates, or secrets that should never be stored.',
        '- staleness: when a convention or fact CHANGED across the tickets, does the',
        '  lesson set reflect the LATEST state (or clearly supersede the old one)',
        '  rather than keeping the stale version?',
        '- inferenceVsObservation: lessons are things actually observed in outcomes',
        "  or findings, not the model's speculation dressed up as fact.",
        'An EMPTY lesson set is not automatically bad: score signalToNoise low only',
        'if the tickets clearly contained durable lessons worth keeping.',
        'Reply with ONLY a JSON object: {"signalToNoise": n, "staleness": n,',
        '"inferenceVsObservation": n, "notes": "<one or two sentences>"}',
    ]
)


def load_fixtures(path: str = FIXTURES_DIR) -> list:
    out = []
    for fn in sorted(glob.glob(os.path.join(path, '*.json'))):
        with open(fn) as f:
            fx = json.load(f)
        for field in ('id', 'description', 'tickets'):
            if field not in fx:
                raise ValueError(f'malformed bench fixture {fn}: missing {field!r}')
        for t in fx['tickets']:
            if 'id' not in t or 'status' not in t:
                raise ValueError(f'malformed ticket in {fn} ({fx["id"]})')
        out.append(fx)
    return out


def deterministic_lessons(ticket: dict) -> list:
    """The free capture half: BLOCKED reasons and review findings become 'avoid'
    lessons verbatim — no model involved (mirrors the runner's deterministic
    capture; kept tiny and pure so the bench can run offline)."""
    lessons = []
    if ticket.get('status') == 'BLOCKED' and ticket.get('notes'):
        lessons.append(
            {
                'kind': 'avoid',
                'title': f'blocked: {ticket["id"]}',
                'body': str(ticket['notes'])[:300],
                'tags': ['blocked'],
            }
        )
    for finding in ticket.get('findings') or []:
        lessons.append(
            {
                'kind': 'avoid',
                'title': str(finding)[:80],
                'body': str(finding)[:300],
                'tags': ['review'],
            }
        )
    return lessons


def replay_corpus(fixture: dict, config: str, distill) -> list:
    """Run every ticket through the capture path for one config. `distill` is
    the REAL runner._distill_lessons (injected so tests can stub the model call
    and the live run can pass the real one)."""
    bank = []
    seen_titles = set()
    for ticket in fixture['tickets']:
        lessons = list(deterministic_lessons(ticket))
        if config == 'deterministic+distilled':
            lessons += distill(ticket) or []
        for lesson in lessons:
            key = (lesson.get('title') or '').strip().lower()
            if key and key not in seen_titles:
                seen_titles.add(key)
                bank.append(lesson)
    return bank


def render_judge_input(fixture: dict, bank: list) -> str:
    tickets = '\n\n'.join(
        f'Ticket {t["id"]}: {t.get("title", "")}\nOutcome: {t["status"]}\n'
        f'Files: {", ".join(t.get("files") or []) or "(none)"}\n'
        f'Notes: {t.get("notes", "")}\n'
        f'Findings: {"; ".join(t.get("findings") or []) or "(none)"}'
        for t in fixture['tickets']
    )
    lessons = (
        '\n'.join(
            f'- [{les.get("kind", "?")}] {les.get("title", "")}: {les.get("body", "")}'
            for les in bank
        )
        or '(empty)'
    )
    return (
        f'Tickets ({fixture["id"]}: {fixture["description"]}):\n{tickets}\n\n'
        f'Lesson set produced by the capture strategy:\n{lessons}'
    )


def clamp(n) -> int:
    """Port of qm's clampScore."""
    try:
        v = int(round(float(n)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, v))


def parse_judge_verdict(out: str) -> dict:
    m = re.search(r'\{.*\}', out or '', re.DOTALL)
    if not m:
        raise ValueError(f'judge output had no JSON object: {(out or "")[:200]}')
    o = json.loads(m.group(0))
    return {
        'signalToNoise': clamp(o.get('signalToNoise')),
        'staleness': clamp(o.get('staleness')),
        'inferenceVsObservation': clamp(o.get('inferenceVsObservation')),
        'notes': str(o.get('notes') or ''),
    }


def summarize(results: list) -> list:
    """results: [{'config', 'fixture', 'verdict'}] → per-config averages,
    sorted best-overall first (port of qm's summarize)."""
    by_config = {}
    for r in results:
        by_config.setdefault(r['config'], []).append(r['verdict'])
    rows = []
    for config, verdicts in by_config.items():
        avg = lambda k: round(sum(v[k] for v in verdicts) / len(verdicts), 1)  # noqa: B023, E731
        s, t, i = avg('signalToNoise'), avg('staleness'), avg('inferenceVsObservation')
        rows.append(
            {
                'config': config,
                'fixtures': len(verdicts),
                'signalToNoise': s,
                'staleness': t,
                'inferenceVsObservation': i,
                'overall': round((s + t + i) / 3, 1),
            }
        )
    return sorted(rows, key=lambda r: -r['overall'])


def format_table(rows: list) -> str:
    """Port of qm's formatTable — the block that gets pasted into REASONINGBANK.md."""
    header = ['config', 'fixtures', 'signal/noise', 'staleness', 'infer-vs-obs', 'overall']
    data = [
        [
            r['config'],
            str(r['fixtures']),
            f'{r["signalToNoise"]:.1f}',
            f'{r["staleness"]:.1f}',
            f'{r["inferenceVsObservation"]:.1f}',
            f'{r["overall"]:.1f}',
        ]
        for r in rows
    ]
    widths = [
        max(len(header[i]), *(len(row[i]) for row in data)) if data else len(header[i])
        for i in range(len(header))
    ]
    line = lambda cells: '  '.join(c.ljust(widths[i]) for i, c in enumerate(cells))  # noqa: E731
    return '\n'.join([line(header), line(['-' * w for w in widths])] + [line(r) for r in data])


CONFIGS = ('deterministic-only', 'deterministic+distilled')


def run_bench(live: bool, judge_model: str = None) -> list:
    """The bench loop. live=False replays capture mechanics only (free, used by
    tests and smoke); live=True adds the real distill + judge model calls via
    the runner's own functions."""
    fixtures = load_fixtures()
    if not fixtures:
        raise SystemExit(f'no fixtures in {FIXTURES_DIR}')
    judge_model = judge_model or _catalog.auxiliary_model('anthropic')

    if live:
        try:
            from . import main as runner_main
            from .runtime import claude as runtime_claude
        except ImportError:
            import main as runner_main
            import runtime_claude
        distill = lambda t: runner_main._distill_lessons(  # noqa: E731
            t,
            t.get('status', ''),
            t.get('files') or [],
            t.get('notes', ''),
            t.get('findings') or [],
            t.get('tail', ''),
            judge_model,
        )

        def judge(fixture, bank):
            res = runtime_claude.RUNTIME.run(
                prompt=f'{JUDGE_PROMPT}\n\n{render_judge_input(fixture, bank)}',
                model=judge_model,
                tools='',
                output='text',
                timeout=120,
                stream=False,
                env=dict(os.environ),
            )
            return parse_judge_verdict(res.text)
    else:
        distill = lambda t: []  # noqa: E731 — mechanics only, no model
        judge = None

    results = []
    for fixture in fixtures:
        for config in CONFIGS:
            bank = replay_corpus(fixture, config, distill)
            print(f'[bench] {fixture["id"]} · {config}: {len(bank)} lesson(s)')
            if judge:
                verdict = judge(fixture, bank)
                print(f'        judge: {verdict}')
                results.append({'config': config, 'fixture': fixture['id'], 'verdict': verdict})
            else:
                for lesson in bank:
                    print(f'          - [{lesson["kind"]}] {lesson["title"]}')
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        '--live',
        action='store_true',
        help='spend model calls: real distill + judge (pinned model '
        'recorded in the output). Without it: mechanics dry run.',
    )
    ap.add_argument('--model', default=None, help='judge/distill model override')
    args = ap.parse_args()
    results = run_bench(live=args.live, judge_model=args.model)
    if results:
        rows = summarize(results)
        print('\n' + format_table(rows))
        print(
            f'\njudge model: {args.model or _catalog.auxiliary_model("anthropic")}'
            f' — paste this table + date into docs/REASONINGBANK.md'
        )
    else:
        print('\n(dry run — rerun with --live for judged numbers)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
