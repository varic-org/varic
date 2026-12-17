"""The four steps of `run_chain`'s per-ticket loop that lift out on their own.

`run_chain` is one long pipeline whose locals flow forward: `cwd`, `result`,
`pre_impl_head`, `cfg` and a dozen others are set early and read to the very end. Most of
it therefore cannot be cut into functions without inventing a carrier object for the
locals — which would trade one hidden frame for another and buy nothing. These four are
the exceptions. Each takes what it needs, returns the little it produces, and nothing
downstream depends on its internals:

    prepare_ticket_workspace   the sub-worktree, or the run worktree for a single ticket
    recall_lessons             ReasoningBank recall — returns the two prompt blocks
    review_passes              the advisory bughunter + architect passes
    land_ticket                merge into the run branch, then mark the ticket done

`continue` BECAME `return`. Each of these was inline in a `for` loop wrapped in
`try/finally`, and two ended in `continue`. Returning a sentinel that the caller turns back
into `continue` keeps the `finally` running exactly when it ran before — including the one
`continue` that sits INSIDE `with shared.merge_lock:`, which released the lock on its way
out and still does, because a `return` leaves the `with` the same way.

`review_passes` APPENDS to the findings list rather than returning one. The original
extended `cap_findings` incrementally across two independently `try/except`-wrapped passes;
accumulating and returning at the end would silently drop the bughunter's findings if the
architect pass ever raised past its own handler.

A sibling of main (see `main._seam_module` for why the import below is indirect). Anything
this module needs from main is reached as `main.<name>` rather than imported by value:
`main` stays the namespace of record, so every monkeypatch the tests apply to `main` still
reaches this code.
"""

import os
import subprocess
import sys

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']

#: Names the stage in a ticket's review note when it is not the line-by-line review.
ARCH_LABEL = 'Architecture review: '


def prepare_ticket_workspace(batch, shared, tid: str):
    """The worktree this ticket is implemented in, or None if it could not be made.

    Returns `(cwd, ticket_branch, ticket_wt)`; `ticket_wt` is None for a
    single-ticket batch, which works directly in the run worktree. None means the
    ticket has ALREADY been blocked and patched — the caller only has to `continue`,
    which is what the `continue` inlined here used to do.
    """
    if batch.single:
        # Single-ticket batch: work directly in run worktree, no sub-worktree needed.
        cwd = batch.worktree_path
        ticket_branch = batch.branch
        ticket_wt: str | None = None
    else:
        ticket_branch = f'{batch.branch}-t-{tid}'
        # Beside the run worktree, in its home (worktree_home): hooks' tools resolve.
        home = os.path.dirname(batch.worktree_path)
        ticket_wt = os.path.join(
            home, f'varic-wt{os.getenv("VARIC_TAG", "")}-{batch.job_num}-{tid}'
        )
        wt = main._git(
            [
                '-C',
                batch.worktree_path,
                'worktree',
                'add',
                '-b',
                ticket_branch,
                ticket_wt,
                'HEAD',
            ],
            check=False,
        )
        if wt.returncode != 0:
            print(
                f'[varic-runner] Ticket {tid}: worktree creation failed — blocking.',
                flush=True,
            )
            with shared.result_lock:
                shared.blocked_ids.append(tid)
            main._patch_ticket_status(
                tid,
                'blocked',
                batch.base_url,
                batch.headers,
                note='⚠ Worktree creation failed — could not create an isolated workspace for this ticket.',
            )
            return None
        cwd = ticket_wt
        main._worktree_home.prepare(cwd)  # the repo's hook helper: its own hooks run here
        # The injected rulebook lives only in the parent worktree (untracked +
        # excluded), so it is NOT in this sub-worktree's HEAD. Write it here too so
        # the worker can read it. Shares the common .git exclude → never committed.
        main._inject_rulebook(cwd, batch.rulebook_export)
        # Same reasoning for the user's env files: a sub-worktree is a fresh
        # checkout of TRACKED files, so it has none. Non-empty only on local
        # delivery (that is the only path that materialises any), so this is
        # gated by construction — copy them across from the parent worktree.
        if main._MATERIALISED_ENV_FILES:
            main._carry_env_files_into(batch.worktree_path, cwd)
        # And for the screenshot rail's crops (EVIDENCE_THROUGH_PLAN §7): the prompt
        # names `.varic_record/marks/…` paths that exist only in the parent worktree — carry
        # the directory across, same shared-exclude reasoning as the env files.
        main._mark_assets_mod.carry_into(batch.worktree_path, cwd)
    return cwd, ticket_branch, ticket_wt


def recall_lessons(batch, shared, tid: str, ticket: dict, slug: str):
    """ReasoningBank recall for one ticket: `(worker_lessons, review_lessons)`.

    Both are empty in every mode but `on` — shadow computes the recall and records
    the would-have-injected ids in `shared.recalled_map`, but returns '' so the
    produced diff stays byte-identical to off.
    """
    # ReasoningBank recall (once per ticket): the implementer sees agent-scoped
    # lessons; the reviewers see only 'avoid' lessons (known recurring issues).
    # Prompt-only — fail-soft (_fetch_lessons returns ('', []) on any error).
    worker_lessons, recalled_ids = ('', [])
    review_lessons = ''
    if batch.rb_recall:
        # Leading recall tag: claim domain_tag → claim stream name → agent
        # slug. Both claim fields are additive and default to '', so an older
        # control plane recalls exactly as it does today.
        tag_hints = main._ticket_tag_hints(
            slug, ticket, stream_slug=batch.stream_name, domain_tag=batch.claim_domain_tag
        )
        path_hints = main._ticket_path_hints(ticket)
        fetched_worker, recalled_ids = main._fetch_lessons(
            batch.base_url, batch.headers, agent=slug, tags=tag_hints, paths=path_hints
        )
        # count_hit=False: this is the SAME ticket's recall, narrowed for the
        # reviewers. Its ids are discarded (provenance is the implementer's
        # recall above), so it must not bump hit_count either — one ticket is
        # one hit, or helped/hit stops meaning the same thing per kind.
        fetched_review, _ = main._fetch_lessons(
            batch.base_url,
            batch.headers,
            agent=slug,
            kind='avoid',
            tags=tag_hints,
            paths=path_hints,
            count_hit=False,
        )
        # SHADOW: compute recall + record the would-have-injected ids, but pass
        # EMPTY strings to the prompts so the diff is byte-identical to off (the
        # observation line is logged once, with the captured count, in _capture_lessons).
        if batch.rb_inject:
            worker_lessons, review_lessons = fetched_worker, fetched_review
        if recalled_ids:
            with shared.result_lock:
                shared.recalled_map[tid] = recalled_ids
    return worker_lessons, review_lessons


def review_passes(
    batch,
    tid: str,
    ticket: dict,
    cfg: dict,
    cwd: str,
    pre_impl_head: str,
    result,
    review_lessons: str,
    findings: list,
    unrun: list | None = None,
) -> bool:
    """The advisory bughunter and architect passes, and the fixes they drive.

    Appends anything either pass finds to `findings` (the caller's ReasoningBank
    capture list) as it goes — see the module docstring for why it appends rather
    than returning. Both passes are individually fail-soft: lint has already hard-
    gated, so a review that dies just logs and proceeds.

    RETURNS whether the reviews that were configured actually reached a verdict. A
    pass that died (timeout, CLI error, a credential that answered with a 401) leaves
    `findings` empty, which is indistinguishable from "reviewed, found nothing" — and
    the ReasoningBank credits a clean run on exactly that emptiness. So the fact
    travels separately from the findings; see lessons.capture_lessons(verified=…).

    `unrun` collects, per stage that reached no verdict, the sentence the ticket shows for
    it (`review_gate.why_not`), including a stage skipped because its persona is absent.
    """
    verified = True
    review_gate = main._seam_module('review_gate')

    def not_run(why: str, label: str = '') -> None:
        nonlocal verified
        verified = False
        if unrun is not None and not any(why in said for said in unrun):
            unrun.append(f'{label}{why}')

    def skipped(stage: str, label: str = '') -> None:
        why = review_gate.no_persona()
        print(
            f'[varic-runner] {stage} review: SKIPPED on {tid} ({why}) — proceeding UNVERIFIED.',
            flush=True,
        )
        not_run(why, label)

    # PR 2a: tier-gated adversarial review. After the ticket implements clean and
    # passes lint, spawn the bughunter persona on the review model against this
    # ticket's diff and feed concrete correctness issues back through _fix_attempt.
    # Advisory/non-blocking — lint already hard-gates; any failure here just logs
    # and proceeds. Every tier runs the bughunter review now.
    review_kind = cfg.get('review')
    if review_kind == 'bughunter' and not main._BUGHUNTER_PERSONA:
        skipped('Bughunter')
    elif review_kind == 'bughunter':
        try:
            bughunter_model = (cfg.get('agent_models') or {}).get('bughunter') or batch.review_model
            issues = main._bughunter_review(
                ticket,
                cwd,
                pre_impl_head,
                bughunter_model,
                batch.base_url,
                batch.token,
                batch.extra_env,
                lessons=review_lessons,
                creds=batch.claude_creds,
                effort=main._review_stage_effort(
                    bughunter_model, batch.review_model, batch.review_effort
                ),
                knowledge=batch.knowledge_block,
            )
            if issues:
                findings.extend(issues)
                print(
                    f'[varic-runner] Bughunter review: {len(issues)} issue(s) on {tid}.',
                    flush=True,
                )
                main._fix_attempt(
                    ticket,
                    issues,
                    cwd,
                    batch.base_url,
                    batch.token,
                    batch.worker_model,
                    batch.extra_env,
                    creds=batch.claude_creds,
                    effort=batch.worker_effort,
                )
                # A review-driven fix can break lint — re-verify, best-effort, non-blocking.
                fails = main._verify_ticket(ticket.get('type', ''), result.files, cwd)
                if fails:
                    main._fix_attempt(
                        ticket,
                        fails,
                        cwd,
                        batch.base_url,
                        batch.token,
                        batch.worker_model,
                        batch.extra_env,
                        creds=batch.claude_creds,
                        effort=batch.worker_effort,
                    )
            else:
                print(f'[varic-runner] Bughunter review: clean on {tid}.', flush=True)
        except Exception as exc:
            not_run(review_gate.why_not(exc))
            print(
                f'[varic-runner] Bughunter review: failed ({exc!r}) on {tid} — proceeding '
                f'UNVERIFIED.',
                flush=True,
            )

    # PR 2b: tier-gated architectural review, gated to CROSS-CUTTING changes. Runs
    # after the bughunter pass (line-level) and before the merge. Looks for structural
    # problems and feeds them back through _fix_attempt. Advisory/non-blocking — same
    # contract as bughunter. low (arch_review=None) skips this.
    if cfg.get('arch_review') == 'architect':
        try:
            # Recompute the changed files LIVE: prior lint/bughunter fixes may have
            # touched files beyond the worker's original result.files, so the gate and
            # the re-lint must reflect the current diff, not the stale worker list.
            changed_now = [
                f
                for f in subprocess.run(
                    ['git', '-C', cwd, 'diff', '--name-only', pre_impl_head, 'HEAD'],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout.split()
                if f
            ] or result.files
            cross_cutting = main._is_cross_cutting(changed_now)
            if cross_cutting and not main._ARCHITECT_PERSONA:
                skipped('Architect', ARCH_LABEL)
            elif cross_cutting:
                architect_model = (cfg.get('agent_models') or {}).get(
                    'architect'
                ) or batch.review_model
                arch_issues = main._architect_review(
                    ticket,
                    cwd,
                    pre_impl_head,
                    architect_model,
                    batch.base_url,
                    batch.token,
                    batch.extra_env,
                    lessons=review_lessons,
                    creds=batch.claude_creds,
                    effort=main._review_stage_effort(
                        architect_model, batch.review_model, batch.review_effort
                    ),
                    knowledge=batch.knowledge_block,
                )
                if arch_issues:
                    findings.extend(arch_issues)
                    print(
                        f'[varic-runner] Architect review: {len(arch_issues)} issue(s) on {tid}.',
                        flush=True,
                    )
                    main._fix_attempt(
                        ticket,
                        arch_issues,
                        cwd,
                        batch.base_url,
                        batch.token,
                        batch.worker_model,
                        batch.extra_env,
                        creds=batch.claude_creds,
                        effort=batch.worker_effort,
                    )
                    relint = main._verify_ticket(ticket.get('type', ''), changed_now, cwd)
                    if relint:
                        main._fix_attempt(
                            ticket,
                            relint,
                            cwd,
                            batch.base_url,
                            batch.token,
                            batch.worker_model,
                            batch.extra_env,
                            creds=batch.claude_creds,
                            effort=batch.worker_effort,
                        )
                else:
                    print(f'[varic-runner] Architect review: clean on {tid}.', flush=True)
        except Exception as exc:
            not_run(review_gate.why_not(exc), ARCH_LABEL)
            print(
                f'[varic-runner] Architect review: failed ({exc!r}) on {tid} — proceeding '
                f'UNVERIFIED.',
                flush=True,
            )
    return verified


def land_ticket(
    batch,
    shared,
    tid: str,
    ticket: dict,
    cwd: str,
    ticket_branch: str,
    ticket_wt,
    result,
    review_note: str = '',
) -> bool:
    """Merge the ticket branch into the run branch and mark the ticket done.

    False means the merge could not be made to hold even after the review model
    rebased it: the ticket is already blocked and patched, and the caller only has to
    `continue`. True means it landed, and the caller marks the ReasoningBank capture
    status `done`. `review_note` is why the ticket was not reviewed ('' when it was): it
    rides the done report and is kept for the pull request.

    The `shared.merge_lock` / `shared.result_lock` nesting here is the ONLY place the
    two general locks meet, and it is lifted verbatim: merge first, result inside it.
    """
    if not batch.single and ticket_wt:
        with shared.merge_lock:
            # A hook refusing the merge is not a conflict: never the review model's to rebase.
            merged, refused = main._worktree_home.merge(batch.worktree_path, ticket_branch)
            if not merged:
                rebased = False
            if not merged and not refused:
                print(
                    f'[varic-runner] Ticket {tid}: merge conflict — asking the review model to rebase.',
                    flush=True,
                )
                rebased = main._rebase_with_review_model(
                    ticket,
                    ticket_branch,
                    batch.branch,
                    cwd,
                    batch.base_url,
                    batch.token,
                    batch.extra_env,
                    model=batch.review_model,
                    creds=batch.claude_creds,
                    effort=batch.review_effort,
                )
                refused = rebased and main._commit_guard.after_rebase(ticket, cwd, batch.branch)
                rebased = rebased and not refused  # a rebase is a change too: checked again
                if rebased:
                    rebased, refused = main._worktree_home.merge(batch.worktree_path, ticket_branch)
            if not merged and not rebased:
                print(
                    f'[varic-runner] Ticket {tid}: merge failed after rebase — blocking.',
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
                    note=f'⚠ {refused}'
                    if refused
                    else f'⚠ Merge into {batch.branch} failed after rebase (conflict) — needs manual resolution.',
                )
                main.record_metric(batch, tid, ticket, 'blocked', result.metrics)
                main._git(['worktree', 'remove', ticket_wt, '--force', '--force'], check=False)
                main._git(
                    ['-C', batch.worktree_path, 'branch', '-D', ticket_branch],
                    check=False,
                )
                return False
            print(f'[varic-runner] Ticket {tid}: merged into {batch.branch}.', flush=True)
        main._git(['worktree', 'remove', ticket_wt, '--force', '--force'], check=False)
        main._git(['-C', batch.worktree_path, 'branch', '-D', ticket_branch], check=False)

    with shared.result_lock:
        shared.done_ids.append(tid)
        if review_note:
            shared.review_notes[tid] = review_note
    # `review_note` goes on every done report, empty included: '' is "it was reviewed".
    main._patch_ticket_status(
        tid,
        'done',
        batch.base_url,
        batch.headers,
        result.metrics.get('cost_usd'),
        result.metrics.get('turns'),
        note=result.notes,
        review_note=review_note,
    )
    main.record_metric(batch, tid, ticket, 'done', result.metrics)
    return True


def block_ticket(
    batch, shared, tid: str, ticket: dict, result, ticket_wt, ticket_branch, cwd='', base=''
) -> None:
    """Report a BLOCKED ticket, take its commits back off the branch (`base`: the ticket's
    original HEAD) and drop its sub-worktree and branch: after the worker's retry ladder, or
    when `commit_guard` refuses the final change."""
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
    ) + main._commit_guard.take_back(cwd, base)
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
    if ticket_wt:  # even when its folder is gone: unlocks and deregisters it
        main._git(['worktree', 'remove', ticket_wt, '--force', '--force'], check=False)
        main._git(['-C', batch.worktree_path, 'branch', '-D', ticket_branch], check=False)
