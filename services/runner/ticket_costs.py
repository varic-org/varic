#!/usr/bin/env python3
"""Per-ticket cost report for the runner. Pure Python — no AI, no Django, no DB.

Reads the append-only JSONL the runner writes (one record per ticket-run) and prints
per-run lines plus per-ticket and grand totals. Run it on the runner host anytime:

    python3 runner/ticket_costs.py                 # everything
    python3 runner/ticket_costs.py GE-122          # one ticket's history
    python3 runner/ticket_costs.py --owner alice   # filter by owner
    python3 runner/ticket_costs.py --since 2026-06-17   # records on/after a date
    python3 runner/ticket_costs.py --totals        # per-ticket totals only

The JSONL lives at runner/metrics/ticket_costs.jsonl by default (override with --file).
"""

import argparse
import json
import os
from collections import defaultdict

DEFAULT_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'metrics', 'ticket_costs.jsonl'
)


def _load(path, ticket=None, owner=None, since=None):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ticket and r.get('ticket') != ticket:
                continue
            if owner and r.get('owner') != owner:
                continue
            if since and (r.get('ts', '') < since):
                continue
            rows.append(r)
    return rows


def _fmt_cost(v):
    """A run on a cost-less runtime (Codex, unpriced model) legitimately has NO
    dollar figure. Render the absence — formatting None as $0.0000 would report a
    spend that never happened, and '.4f' on None is a TypeError anyway."""
    return '-' if v is None else f'${v:.4f}'


def _fmt_int(n):
    return f'{n:,}' if isinstance(n, int) else '-'


def main():
    ap = argparse.ArgumentParser(description='Per-ticket runner cost report (no AI).')
    ap.add_argument('ticket', nargs='?', help='filter to one ticket id (e.g. GE-122)')
    ap.add_argument('--owner', help='filter by owner')
    ap.add_argument('--since', help='ISO date/time lower bound, e.g. 2026-06-17')
    ap.add_argument('--totals', action='store_true', help='per-ticket totals only')
    ap.add_argument('--file', default=DEFAULT_FILE, help='path to the JSONL metrics file')
    args = ap.parse_args()

    rows = _load(args.file, args.ticket, args.owner, args.since)
    if not rows:
        print(f'No metrics found in {args.file}' + (f' for {args.ticket}' if args.ticket else ''))
        return

    rows.sort(key=lambda r: r.get('ts', ''))

    if not args.totals:
        print(
            f'{"timestamp":<22} {"ticket":<8} {"route":<11} {"status":<8} '
            f'{"turns":>5} {"in":>8} {"out":>8} {"cacheRd":>9} {"cost":>9}'
        )
        print('-' * 100)
        for r in rows:
            print(
                f'{r.get("ts", "")[:22]:<22} {str(r.get("ticket", "")):<8} '
                f'{str(r.get("route") or "-"):<11} {str(r.get("status", "")):<8} '
                f'{str(r.get("turns") if r.get("turns") is not None else "-"):>5} '
                f'{_fmt_int(r.get("input_tokens")):>8} {_fmt_int(r.get("output_tokens")):>8} '
                f'{_fmt_int(r.get("cache_read")):>9} {_fmt_cost(r.get("cost_usd")):>9}'
            )
        print()

    # Per-ticket aggregate.
    agg = defaultdict(lambda: {'runs': 0, 'cost': 0.0})
    for r in rows:
        a = agg[r.get('ticket', '?')]
        a['runs'] += 1
        a['cost'] += r.get('cost_usd', 0.0) or 0.0
    print(f'{"ticket":<10} {"runs":>5} {"total cost":>12}')
    print('-' * 30)
    for tid in sorted(agg):
        a = agg[tid]
        print(f'{tid:<10} {a["runs"]:>5} ${a["cost"]:>11.4f}')
    grand = sum(r.get('cost_usd', 0.0) or 0.0 for r in rows)
    print('-' * 30)
    print(f'{"TOTAL":<10} {len(rows):>5} ${grand:>11.4f}')


if __name__ == '__main__':
    main()
