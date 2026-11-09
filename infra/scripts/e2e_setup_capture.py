#!/usr/bin/env python3
"""Run setup v2 for real, and say honestly whether it verified.

R1: if the model is part of the feature, the model is part of the test. This spends real money
in a real throwaway worktree, so it is deliberately in no gate -- it is the evidence you produce
before quoting a number, not a thing that runs on every change.

    python3 infra/scripts/e2e_setup_capture.py --model <id> \
        --repo /path/to/a/clean/clone --approve-all
    # on your own server: --model endpoint/<name> --endpoint http://localhost:11434

The model is the one you name -- nothing is picked for you. A hosted model's CLI reads its own
login; `--endpoint` (with `--endpoint-token`/`--wire` where the server needs them) is dialled
by Varic's own loop.

`--approve` is the human standing in for themselves: only the commands named there proceed past
an ASK, and what was approved is printed. Nothing is approved by default, and no list can
approve a STOP.

The `--plan` and `--real-model` lanes that used to sit here drove the v1 planner against a
hand-written `SetupRecipe`. Both went with it on 2026-09-20, along with the fixtures they read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, '..', '..', 'services'))

from setup_core.vocab import FAILED, NOT_RUN, OK, SKIPPED  # noqa: E402

_MARK = {OK: 'ok', FAILED: 'FAILED', SKIPPED: 'skipped', NOT_RUN: 'not run'}


def _agent_lane(args) -> int:
    """Setup v2 (D2): the agent runs commands itself; Varic classifies each and judges the end.

    Real model, real money, a real throwaway worktree. Prints every command the agent ran with
    its verdict, then Varic's own end-check result -- the agent saying "it works" is not it.
    """
    sys.path.insert(0, os.path.join(_HERE, '..', '..', 'services'))
    from setup_engine import llm as setup_llm
    from setup_engine.conversation import Conversation

    repo = os.path.abspath(args.repo)
    held: dict = {}

    def on_event(ev):
        kind = ev.get('event')
        conv = held.get('conv')
        if kind == 'needs_you' and conv is not None:
            # The human standing in: a permission is yes only under --approve-all; a question
            # takes the agent's own recommendation; a secret is not given.
            ask = ev['ask']
            if ask['kind'] == 'permission':
                value = 'yes' if args.approve_all else 'no'
            else:
                value = ask.get('recommended') or 'skip'
            print(f'  ? {ask.get("question")} -> {value}')
            conv.answer(ask['id'], value)
        elif kind in ('done', 'waiting') and conv is not None:
            # The first message is answered: one message, judged, is what this measures.
            conv.stop()
        if kind == 'step_started':
            print(f'  $ {" ".join(ev.get("argv") or [])}')
        elif kind == 'step_refused':
            print(f'  x {" ".join(ev.get("argv") or [])}  -- refused: {ev.get("why")}')
        elif kind == 'end_check':
            print(f'  end {"pass" if ev.get("passed") else "FAIL"}: {ev.get("detail")}')
        elif kind == 'thinking':
            print(f'  · {ev.get("call")} {ev.get("what") or ""}'.rstrip())

    print(f'repo:  {repo}')
    print(f'model: {args.model}  (real model, real money)')
    started = time.monotonic()
    try:
        machine = None
        if args.in_image:
            from setup_engine import cage as setup_cage

            def machine(path, _image=args.in_image):  # noqa: F811
                return setup_cage.CageMachine(
                    path, image=_image, publish=((4200, 4200), (3000, 3000))
                )

        conv = held['conv'] = Conversation(
            repo,
            model=args.model,
            stronger='',
            endpoint={'base_url': args.endpoint, 'token': args.endpoint_token, 'wire': args.wire}
            if args.endpoint
            else None,
            on_event=on_event,
            machine=machine,
            approved=[a for a in args.approve.split(',') if a.strip()],
        )
        conv.run()
        out = conv.outcome or {
            'verified': False,
            'commands': list(conv.shell.log if conv.shell else []),
            'problems': ['the agent ended without a result block'],
            'end_details': [],
            'app_url': '',
            'runbook': '',
            'model': conv.model,
        }
    except setup_llm.PlannerUnavailable as exc:
        print(f'\nRED: no model was reachable -- {exc}', file=sys.stderr)
        return 2
    elapsed = time.monotonic() - started
    if args.json_out:
        with open(args.json_out, 'w', encoding='utf-8') as fh:
            json.dump(out, fh, indent=2)
    print('\n' + '=' * 72)
    print(f'  shell calls: {len(out["commands"])}   model: {out["model"]}   {elapsed:.0f}s')
    for c in out['commands']:
        if 'write' in c:
            mark = 'x' if c.get('refused') else 'w'
            print(
                f'  {mark} [file] write {c["write"][:64]:64} {c.get("refused") or f"{c.get('bytes', 0)} bytes"}'
            )
            continue
        mark = 'x' if c.get('refused') else ('~' if c.get('background') else ' ')
        tail = c.get('refused') or (
            f'service {c["background"]}' if c.get('background') else f'exit {c.get("exit_code")}'
        )
        print(f'  {mark} [{c["verdict"]:4}] {" ".join(c["argv"])[:70]:70} {tail}')
    for p in out['problems']:
        print(f'  problem: {p}')
    for d in out['end_details']:
        print(f'  end {"pass" if d["passed"] else "FAIL"}: {d["detail"]}')
    print(f'  app_url: {out["app_url"] or "(none)"}')
    print(f'  where:   {out.get("where_note", "")}')
    print(f'  runbook: {len(out["runbook"])} chars')
    if out.get('blocked_by'):
        print(f'  BLOCKED: {out["blocked_by"]}')
    elif out.get('partial'):
        print(f'  PARTIAL: {out.get("why_partial")}')
    elif out['verified']:
        print('  VERIFIED')
    else:
        print('  NOT VERIFIED')
    if out.get('weak_check'):
        print(f'  note: {out["weak_check"]}')
    print('=' * 72 + '\n')
    return 0 if out['verified'] else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default='.')
    ap.add_argument('--approve', default='')
    ap.add_argument(
        '--in-image',
        default='',
        help='run every command inside this container image instead of on this machine',
    )
    ap.add_argument('--json-out', default='')
    ap.add_argument(
        '--approve-all',
        action='store_true',
        help='stand in for a human who approves everything. Records what it '
        'approved; STOP verdicts are still never approved.',
    )
    ap.add_argument('--model', required=True, help='the model setup runs on')
    ap.add_argument('--endpoint', default='', help='your own server, for an endpoint/<name> model')
    ap.add_argument('--endpoint-token', default='')
    ap.add_argument('--wire', default='', help="'messages' or 'chat-completions'")
    return _agent_lane(ap.parse_args())


if __name__ == '__main__':
    sys.exit(main())
