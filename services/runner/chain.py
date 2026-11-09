"""`run_chain`: one thread's worth of tickets, start to finish.

For most of this file's history this was a 658-line closure nested inside
`_implement_batch`, which made it unreachable from a test BY CONSTRUCTION. You cannot call
a closure without first running the code that builds its frame, and the 212 lines that
built this one want a live control plane, a claim, a git worktree and a model. So nothing
called it: coverage over these lines was 0 of 220 statements on the day it moved.

It is a module-level function now, and its frame is two explicit objects (see
`chaincontext`) — `batch` for what may only be read, `shared` for the objects its sibling
threads write to as well.

Per ticket: prepare a workspace and recall lessons, produce a diff (the fast path, the
agent loop, or the retry ladder), verify it and run the fix ladder, then hand a clean
result to review and to landing. The four steps that lift out cleanly live in
`chainsteps`; what stayed here is the stretch whose locals flow onward into everything
after it, where a carrier object would have cost more than it bought.

A sibling of main (see `main._seam_module` for why the import below is indirect). Anything
this module needs from main is reached as `main.<name>` rather than imported by value:
`main` stays the namespace of record, so every monkeypatch the tests apply to `main` still
reaches this code — `_run_worker`, `_git`, `_patch_ticket_status`, `BUILD_GATE_ALL` and
`FAST_PATH` are all patched that way somewhere in the suite.
"""

import os
import subprocess
import sys

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']


def run_chain(chain: list[str], batch, shared) -> None:
    """Implement every ticket in one dependency chain, in order.

    `batch` is a `chaincontext.BatchConfig` (read-only), `shared` a
    `chaincontext.SharedState` (written by every chain thread — see its docstring
    for which lock guards what). One call per chain; `_implement_batch` runs up to
    four of them at once over the SAME `shared`.
    """
    # Capture this chain-thread's stdout so each ticket's transcript can be
    # stored. Reset per ticket; unregister when the chain ends.
    main._tee_register()
    review_gate = main._seam_module('review_gate')
    for tid in chain:
        if batch.lease_lost is not None and batch.lease_lost.is_set():
            # The heartbeat thread saw a 409: the server reaper requeued this batch's
            # jobs, so nothing produced from here on will be recorded — another claim
            # will run these tickets. Finish nothing new; say so per ticket.
            print(
                f'[varic-runner] lease lost — not starting ticket {tid} '
                '(the server requeued this batch; another claim will run it)',
                flush=True,
            )
            continue
        main._tee_snapshot_reset()  # isolate this ticket from prior output
        # ReasoningBank per-ticket capture state, consumed in the finally (covers every
        # exit path incl. the early-`continue` blocks). Defaults = nothing learned.
        cap_status = 'blocked'
        cap_result: main.WorkerResult | None = None
        cap_findings: list[str] = []
        # Did a reviewer actually reach a verdict? Empty findings mean "nothing found"
        # ONLY if someone looked; a review that died leaves the same empty list, and
        # the ReasoningBank's clean-run credit reads exactly that emptiness.
        cap_verified = True
        # A run a vendor or a person ended, or a worker that never started, says nothing
        # about the code: it leaves no lesson.
        cap_learn = True
        cwd = pre_impl_head = ticket_branch = ticket_wt = None
        main._stop_mod.enter(tid)  # a Stop for this ticket ends the CLIs this thread runs
        try:
            ticket = batch.tickets[tid]
            # Legacy agent slug: still the lesson-scoping fallback (behind domain_tag
            # and the stream slug) and the chain-grouping key. Empty once the claim
            # stops carrying the field — every consumer already falls through.
            slug = ticket.get('agent', '')
            # Verticals deleted (VERTICALS_TO_KNOWLEDGE_PLAN D1): there is no
            # per-domain body to inject any more. PR 3 puts the project's product
            # intent here, rendered server-side into the claim.
            agent_ctx = ''

            # Every ticket now takes the full review altitude. The preview fast lane
            # used to lower it per-ticket for a preview-approved build; it went with the
            # feature, and `_build_gate` (below) runs for every ticket regardless.
            cfg = batch.model_config

            prepared = main.prepare_ticket_workspace(batch, shared, tid)
            if prepared is None:
                continue  # already blocked and patched by the step
            cwd, ticket_branch, ticket_wt = prepared

            # Diff base for the PR-2a adversarial review: HEAD before this ticket is
            # implemented. Captured here so it works for BOTH single (run worktree) and
            # multi-ticket (per-ticket sub-worktree) cwd shapes.
            pre_impl_head = subprocess.run(
                ['git', '-C', cwd, 'rev-parse', 'HEAD'],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()

            worker_lessons, review_lessons = main.recall_lessons(batch, shared, tid, ticket, slug)

            result = None
            premap_pack = ''  # set below for upper tiers; kept in scope for the retry ladder.
            premap_note = ''  # why a configured pre-map did not run; rides the run note.
            packs_block = ''  # set in the agent-loop branch; kept in scope for the retry ladder.
            if main.FAST_PATH == '1':
                ranked = main._relevant_files(ticket, cwd)
                if main._route_ticket(ticket, ranked) == 'simple':
                    files = []
                    for path, _ in ranked[:3]:
                        try:
                            with open(os.path.join(cwd, path)) as f:
                                files.append((path, f.read()))
                        except OSError:
                            pass
                    if files:
                        print(
                            f'[varic-runner] Ticket {tid}: trying fast path (single shot).',
                            flush=True,
                        )
                        # The fast path must NEVER break the run — it is an optimisation that
                        # degrades to the agent loop. An uncaught exception here would escape
                        # _implement_batch and, with no try/finally on the heartbeat, wedge the
                        # whole base-branch run (zombie heartbeat → lease never expires → reaper
                        # blind). Catch everything and fall back to the loop.
                        try:
                            result = main._run_fast_path(
                                ticket,
                                cwd,
                                files,
                                batch.worker_model,
                                batch.extra_env,
                                creds=batch.claude_creds,
                                effort=batch.worker_effort,
                            )
                        except main.NoProjectCredential as exc:
                            # The refusal must hold: never fall through to the
                            # agent loop, which would borrow ambient auth.
                            print(f'[varic-runner] Ticket {tid}: {exc}', flush=True)
                            result = main._credential_refusal_result(ticket, exc, 'fast-path')
                        except Exception as exc:
                            print(
                                f'[varic-runner] Ticket {tid}: fast-path crashed ({exc!r}) → fallback.',
                                flush=True,
                            )
                            result = None

            if result is None:
                print(
                    f'[varic-runner] Ticket {tid}: starting worker (agent loop, model={batch.worker_model}).',
                    flush=True,
                )
                # PR 2b: read-only sherlock pre-map for the upper tiers, injected into the
                # worker prompt so it places the change correctly. Advisory — failure just
                # proceeds context-free. Only the agent loop (fast path is context-free by design).
                if cfg.get('premap') == 'sherlock' and not main._SHERLOCK_PERSONA:
                    why = review_gate.no_persona()
                    premap_note = f'pre-map: skipped ({why})'
                    print(
                        f'[varic-runner] Sherlock pre-map: SKIPPED on {tid} ({why}) — proceeding.',
                        flush=True,
                    )
                elif cfg.get('premap') == 'sherlock':
                    try:
                        sherlock_model = (cfg.get('agent_models') or {}).get(
                            'sherlock'
                        ) or batch.review_model
                        premap_pack = main._sherlock_premap(
                            ticket,
                            cwd,
                            sherlock_model,
                            batch.base_url,
                            batch.token,
                            batch.extra_env,
                            creds=batch.claude_creds,
                            effort=main._review_stage_effort(
                                sherlock_model, batch.review_model, batch.review_effort
                            ),
                        )
                        if premap_pack:
                            print(
                                f'[varic-runner] Sherlock pre-map: {len(premap_pack)} chars for {tid}.',
                                flush=True,
                            )
                    except Exception as exc:
                        why = main._stop_mod.fit(review_gate.why_not(exc), 160)
                        premap_note = f'pre-map: failed ({why})'
                        print(
                            f'[varic-runner] Sherlock pre-map failed ({exc!r}) on {tid} — proceeding.',
                            flush=True,
                        )
                # Enhancement #3: auto-detected stack packs composed onto the worker role.
                # Repo-level detection is memoized per worktree; reviewers don't get packs in
                # this slice (easy follow-up: thread packs_block into bughunter/architect).
                packs_block = main.packs_for(batch, shared, cwd, slug)
                if packs_block:
                    print(
                        f'[varic-runner] Ticket {tid}: stack packs injected ({len(packs_block)} chars).',
                        flush=True,
                    )
                result = main._run_worker(
                    ticket,
                    agent_ctx,
                    cwd,
                    batch.base_url,
                    batch.token,
                    batch.extra_env,
                    batch.worker_model,
                    context_pack=premap_pack,
                    lessons=worker_lessons,
                    packs=packs_block,
                    creds=batch.claude_creds,
                    effort=batch.worker_effort,
                    knowledge=batch.knowledge_block,
                    plan=batch.plan_block,
                )

            if result.status == 'BLOCKED':
                # A block here = "no changes produced". Before tearing down, run the bounded
                # retry ladder (re-roll → forced fast-path); a recovered ticket
                # falls through into the normal verify/review pipeline below.
                result = main._retry_blocked_ticket(
                    result,
                    ticket,
                    agent_ctx,
                    cwd,
                    batch.base_url,
                    batch.token,
                    batch.extra_env,
                    batch.worker_model,
                    context_pack=premap_pack,
                    lessons=worker_lessons,
                    packs=packs_block,
                    creds=batch.claude_creds,
                    effort=batch.worker_effort,
                    knowledge=batch.knowledge_block,
                    plan=batch.plan_block,
                )

            cap_result = result  # ReasoningBank: capture the outcome (status defaults to blocked)

            if result.status == main._nochange.STATUS:
                # The repo already satisfies the ticket and the tree is clean: nothing to
                # verify, review or merge. land_ticket only reports it done (with the note).
                print(f'[varic-runner] Ticket {tid}: DONE — {result.notes}', flush=True)
                if main.land_ticket(
                    batch, shared, tid, ticket, cwd, ticket_branch, ticket_wt, result
                ):
                    cap_status = 'done'
                continue

            if result.status == 'BLOCKED':
                cap_learn = result.error_kind != 'infra'
                print(f'[varic-runner] Ticket {tid}: BLOCKED — {result.notes}', flush=True)
                with shared.result_lock:
                    shared.blocked_ids.append(tid)
                    shared.batch_errors[tid] = (
                        result.error_kind or 'agent',
                        result.error_message or result.notes or 'no changes produced',
                    )
                # Infra failure: the structured message IS the note — never the
                # misleading 'no changes produced — ticket path issue' (the agent
                # never ran, so the path hint is noise).
                note_src = result.error_message if result.error_kind == 'infra' else result.notes
                blocked_note = (
                    note_src
                    if note_src and note_src.startswith('⚠')
                    else f'⚠ {note_src}'
                    if note_src
                    else '⚠ Blocked — no reason reported'
                )
                main._patch_ticket_status(
                    tid,
                    'blocked',
                    batch.base_url,
                    batch.headers,
                    result.metrics.get('cost_usd'),
                    result.metrics.get('turns'),
                    note=blocked_note,
                )
                main.record_metric(batch, tid, ticket, 'blocked', result.metrics)
                if ticket_wt and os.path.exists(ticket_wt):
                    main._git(['worktree', 'remove', ticket_wt, '--force'], check=False)
                    main._git(
                        ['-C', batch.worktree_path, 'branch', '-D', ticket_branch], check=False
                    )
                continue

            if premap_note:
                result.notes = '; '.join(n for n in (result.notes, premap_note) if n)
            fails = main._verify_ticket(ticket.get('type', ''), result.files, cwd)
            # Hard idiom-conformance gate: a wrong-responsive-idiom diff is a REAL blocking fail
            # (same fix→block ladder as lint), not an advisory note. Self-gated + fail-soft.
            fails += main._idiom_conformance_fails(
                cwd, pre_impl_head, batch.responsive_profile, ticket
            )
            # EVERY ticket gets a build, not only the fast-laned ones. A normal ticket
            # was written, READ by review passes, and shipped — nothing ever executed
            # it. Baselined so a repo that was already broken does not fail every
            # ticket forever (see _build_gate_baselined).
            if main.BUILD_GATE_ALL == '1':
                all_fails, all_note = main._build_gate_baselined(cwd, pre_impl_head)
                fails += all_fails
                print(f'[varic-runner] Ticket {tid}: build gate {all_note}.', flush=True)
                # THE OUTCOME MUST LEAVE STDOUT. Every skip branch returns an empty
                # fails list, so on a repo with no package.json / no build script / no
                # npm / a cold clone the gate contributes NOTHING while the release
                # note claims the build runs — 'the gate ran' and 'the gate skipped'
                # are indistinguishable from every surface but this log line. Carried
                # on the RESULT so it rides the same completion payload that already
                # surfaces a blocked ticket's reason (R147), rather than inventing a
                # second reporting channel. (PR #451 review 2)
                if result is not None:
                    result.notes = (
                        (result.notes or '')
                        + ('; ' if result.notes else '')
                        + f'build gate: {all_note}'
                    )
            for attempt in range(2):
                if not fails:
                    break
                fix_model = batch.worker_model
                print(
                    f'[varic-runner] Ticket {tid}: lint fails, fix attempt {attempt + 1} '
                    f'(model={fix_model}).',
                    flush=True,
                )
                main._fix_attempt(
                    ticket,
                    fails,
                    cwd,
                    batch.base_url,
                    batch.token,
                    fix_model,
                    batch.extra_env,
                    creds=batch.claude_creds,
                    effort=batch.worker_effort,
                )
                fails = main._verify_ticket(ticket.get('type', ''), result.files, cwd)
                fails += main._idiom_conformance_fails(
                    cwd, pre_impl_head, batch.responsive_profile, ticket
                )
                if main.BUILD_GATE_ALL == '1':
                    # The RE-GATE's note matters as much as the first one, and it was
                    # dropped: a fix attempt whose baseline skipped reported only
                    # "still failing checks", so nobody could tell a real regression
                    # from a gate that never answered. (PR #451 review 3)
                    re_fails, re_note = main._build_gate_baselined(cwd, pre_impl_head)
                    fails += re_fails
                    print(
                        f'[varic-runner] Ticket {tid}: build gate (after fix '
                        f'attempt {attempt + 1}) {re_note}.',
                        flush=True,
                    )
                    if result is not None:
                        result.notes = (
                            (result.notes or '')
                            + ('; ' if result.notes else '')
                            + f'build gate (retry {attempt + 1}): {re_note}'
                        )

            if fails:
                print(
                    f'[varic-runner] Ticket {tid}: still failing after fix attempts — blocking.',
                    flush=True,
                )
                with shared.result_lock:
                    shared.blocked_ids.append(tid)
                main._patch_ticket_status(
                    tid,
                    'blocked',
                    batch.base_url,
                    batch.headers,
                    result.metrics.get('cost_usd'),
                    result.metrics.get('turns'),
                    note='⚠ Still failing checks after 2 fix attempts: ' + '; '.join(fails),
                )
                main.record_metric(batch, tid, ticket, 'blocked', result.metrics)
                if ticket_wt and os.path.exists(ticket_wt):
                    main._git(['worktree', 'remove', ticket_wt, '--force'], check=False)
                    main._git(
                        ['-C', batch.worktree_path, 'branch', '-D', ticket_branch], check=False
                    )
                continue

            unreviewed: list[str] = []
            cap_verified = main.review_passes(
                batch,
                tid,
                ticket,
                cfg,
                cwd,
                pre_impl_head,
                result,
                review_lessons,
                cap_findings,
                unreviewed,
            )

            # A review is advisory and swallows its own error, a stop included.
            main._stop_mod.supervise.check()
            review_note = main._stop_mod.fit(review_gate.sentences(unreviewed))
            if not main.land_ticket(
                batch, shared, tid, ticket, cwd, ticket_branch, ticket_wt, result, review_note
            ):
                continue
            cap_status = 'done'
            print(f'[varic-runner] Ticket {tid}: DONE.', flush=True)
        except main._stop_mod.RunInterrupted as exc:
            cap_learn = False
            # Stopped, silent for too long, or a vendor error that will not heal: blocked
            # with that reason, no retry, and what the CLI committed stays on the branch.
            main._stop_mod.settle(
                batch,
                shared,
                tid,
                batch.tickets[tid],
                exc,
                cwd,
                pre_impl_head,
                ticket_branch,
                ticket_wt,
            )
        finally:
            main._stop_mod.supervise.leave()
            cap = main._tee_snapshot_reset()
            with shared.result_lock:
                shared.ticket_logs[tid] = cap
                if cap_result and cap_result.files:
                    shared.ticket_files[tid] = list(cap_result.files)
            # ReasoningBank capture (deterministic + optional distill). Fail-soft: any
            # error here must NEVER affect the ticket outcome (it's already recorded).
            # Runs in BOTH shadow and on (shadow learns invisibly); distill is gated
            # off in shadow inside _capture_lessons (rb_distill).
            if batch.rb_capture:
                try:
                    if cap_learn:
                        main.capture_lessons_for(
                            batch,
                            shared,
                            tid,
                            batch.tickets.get(tid, {}),
                            cap_status,
                            cap_result,
                            cap_findings,
                            cap,
                            verified=cap_verified,
                        )
                except Exception as exc:
                    print(
                        f'[varic-runner] Lesson capture failed ({exc!r}) on {tid} — proceeding.',
                        flush=True,
                    )
    main._tee_unregister()
