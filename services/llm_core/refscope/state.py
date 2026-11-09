"""The five scope states, and how a stream resolves to one of them.

`ReadScope` plus its four constructors. `branch_scope` is the one that decides, and
its refusals are deliberate: nothing here ever falls back to the working checkout —
that fall-back IS the 2026-08-15 bug the module docstring records.

`ReadScope` is the one family name this module does NOT reach through the view. It
is its own, and it appears in four RETURN ANNOTATIONS, which this module evaluates at
import time: a view-routed read there would ask the half-built parent for a class it
has not bound yet, from inside its own import.
"""

import os

from .ns import refscope


class ReadScope:
    """The tree ONE chat turn reads, plus why.

    TWO BRANCH NAMES, deliberately. `branch` is the branch actually BEING READ — every tool
    message names it, so "there is no X on branch `main`" is true when the base is what was
    read. `stream_branch` is the stream's own work branch, carried in every stream state even
    when nothing is read from it, because the disclosure the whole feature rests on is the
    difference between the two. Collapsing them would make `ref_base` indistinguishable from
    `ref` at exactly the moment the prompt has to say which one it is.

    `__repr__` is explicit and address-free on purpose: `tape._opts_digest` hashes run_turn's
    kwargs with `default=str`, and an object whose repr carries its memory address would make
    the tape key differ run to run.
    """

    WORKTREE = 'worktree'
    REF = 'ref'
    REF_BASE = 'ref_base'
    UNAVAILABLE = 'unavailable'

    __slots__ = ('repo_path', 'branch', 'stream_branch', 'ref', 'sha', 'state', 'detail')

    def __init__(
        self, state, repo_path='', branch='', ref='', sha='', detail='', stream_branch=None
    ):
        self.state = state
        self.repo_path = repo_path or ''
        self.branch = branch or ''
        # Defaults to `branch`: in every state but ref_base the branch being read IS the
        # stream's own, and making callers repeat it would be one more place to get wrong.
        self.stream_branch = (branch or '') if stream_branch is None else (stream_branch or '')
        self.ref = ref or ''
        self.sha = sha or ''
        self.detail = detail or ''

    @property
    def read_ref(self) -> str:
        """WHAT EVERY GIT READ IN THIS MODULE MUST NAME: the sha pinned when the turn
        started, not the branch name.

        A branch moves. The runner lands jobs on `runner/stream-N` while the user is
        chatting about it, and Streams' AI rebase force-pushes — so a turn that resolved
        the scope once and then read `scope.ref` repeatedly could see a DIFFERENT tree
        with each tool call. The system prompt's file tree is cached on the sha
        (prompts.py), so the prompt could say a file exists while the very next read
        answered "there is no X on branch runner/stream-N" — the false-absence claim
        this whole module exists to prevent. Review mode already had the right shape:
        `get_diff` pins `head_sha` on its first call and the whole review is one
        snapshot. Reported on PR #451.

        Falls back to the ref when no sha resolved — a moving target beats no read.
        """
        return self.sha or self.ref

    @property
    def reads_worktree(self) -> bool:
        """True when the caller must behave EXACTLY as it did before this module existed."""
        return self.state == self.WORKTREE

    @property
    def reads_ref(self) -> bool:
        """True for BOTH ref states — the git plumbing is identical; only the disclosure
        differs. Callers that care which tree it is check `reads_base`."""
        return self.state in (self.REF, self.REF_BASE)

    @property
    def reads_base(self) -> bool:
        """Reading the stream's BASE because the stream has no commits of its own yet."""
        return self.state == self.REF_BASE

    def __repr__(self) -> str:
        return (
            f'ReadScope(state={self.state}, branch={self.branch or "-"}, '
            f'stream={self.stream_branch or "-"}, sha={self.sha[:12] or "-"})'
        )


def worktree_scope(repo_path='') -> ReadScope:
    """General chat: the working checkout, uncommitted edits and all. The default, and the
    only state in which every caller's behaviour is byte-identical to before."""
    return ReadScope(ReadScope.WORKTREE, repo_path=repo_path)


def checkout_scope(repo_path, branch, detail) -> ReadScope:
    """A stream chat that must read the checkout anyway — the vendor-runtime case. Reads the
    worktree (so `reads_worktree` is True and every tool is unchanged) but carries the branch
    and the reason, which the system prompt turns into a disclosure.

    `branch` MAY BE EMPTY, and that is a state, not a mistake: the stream row is gone, or it
    records no work branch. Those are the cases the ref-reading path answers with
    `unavailable`, and a vendor runtime cannot be refused the same way — so the disclosure
    rides `detail` alone (`prompts_branch._CHECKOUT_UNNAMED_NOTE`). What must NOT happen is a
    nameless worktree scope with no detail: that is General chat's shape, and it is what made
    this state silent."""
    return ReadScope(ReadScope.WORKTREE, repo_path=repo_path, branch=branch, detail=detail)


def unavailable_scope(repo_path, branch, detail) -> ReadScope:
    return ReadScope(ReadScope.UNAVAILABLE, repo_path=repo_path, branch=branch, detail=detail)


def branch_scope(repo_path, branch, base_branch='') -> ReadScope:
    """Resolve a stream to the ref its chat should read: its own branch, else its BASE, else
    `unavailable` WITH A REASON.

    NEVER a worktree scope. Reading the checkout when a ref will not resolve is the reported
    bug — the checkout is on whatever branch the user last touched, and nothing names it.
    Reading the stream's declared base is a different thing: a named ref the stream itself
    chose, disclosed as the base.

    THE BASE IS THE NORMAL CASE AT PLAN TIME. A stream's work branch is created by the runner
    on its first job, so between "create stream" and "build" — which is exactly when the user
    is planning in that stream's chat — the branch does not exist. Refusing there leaves plan
    mode with no file tools and an ungrounded plan.

    The failures that remain are genuinely broken and stay distinguished, because they are
    different answers to the user: the folder is gone, it is not a git repository, or neither
    the branch nor its base is in it.
    """
    repo_path = repo_path or ''
    branch = branch or ''
    base_branch = base_branch or ''
    if not branch and not base_branch:
        return refscope.unavailable_scope(
            repo_path, branch, 'this workstream has no work branch recorded.'
        )
    if not repo_path or not os.path.isdir(repo_path):
        return refscope.unavailable_scope(
            repo_path,
            branch,
            "this project's folder isn't on this machine, so its branches cannot be read.",
        )
    rc, _, _ = refscope._git_read(repo_path, ['rev-parse', '--git-dir'])
    if rc != 0:
        return refscope.unavailable_scope(
            repo_path,
            branch,
            "this project's folder is not a git repository, so there is no branch to read.",
        )

    ref, sha = refscope._resolve_branch(repo_path, branch) if branch else ('', '')
    if ref:
        return ReadScope(ReadScope.REF, repo_path=repo_path, branch=branch, ref=ref, sha=sha)

    base_ref, base_sha = (
        refscope._resolve_branch(repo_path, base_branch) if base_branch else ('', '')
    )
    if base_ref:
        return ReadScope(
            ReadScope.REF_BASE,
            repo_path=repo_path,
            branch=base_branch,
            ref=base_ref,
            sha=base_sha,
            stream_branch=branch,
        )
    if not base_branch:
        return refscope.unavailable_scope(
            repo_path,
            branch,
            f"the branch `{branch}` does not exist in this project's folder, and this workstream "
            f'records no base branch to read instead.',
        )
    return refscope.unavailable_scope(
        repo_path,
        branch,
        f"neither this workstream's branch `{branch}` nor its base `{base_branch}` is in this "
        f"project's folder, so there is nothing to read.",
    )


def _resolve_branch(repo_path, branch):
    """Branch name → `(ref, sha)`, via the SAME resolution the Changes pane uses.

    Shared deliberately: chat and the Changes pane must never disagree about which commit a
    stream is, or the user gets one answer from the diff and another from the chat sitting
    beside it. `changes._resolve_ref` prefers a local head, then `origin/<name>`, and
    never fetches.
    """
    try:
        from . import changes

        return changes._resolve_ref(repo_path, branch)
    except Exception:  # noqa: BLE001 — an import/git failure is "unreadable", never a crash
        return '', ''
