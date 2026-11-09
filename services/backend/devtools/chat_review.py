"""Chat Review: a turn that reads what a workstream changed, or is refused before it starts.

With Review armed, `/chat/stream/` hands the model ONE extra read tool, `get_diff`, whose
answers are the Changes pane's own (`stream_diff`): the changed-file list, then one file's
patch at a time. Nothing here knows whether the project is on this computer or in the
cloud; `stream_diff` does, exactly as the pane does.

  * `arm` runs BEFORE any row is written. A Review with no workstream, or with nothing
    readable to compare, is a 400 that names the reason; the transcript is left as it was.
    The summary it reads there is the review's ONE snapshot (`Review.pin`): every later
    read is compared to it, and a branch that moved gets a sentence, never a second diff.
  * A project's own model server that cannot call tools is handed the same diff as TEXT,
    built here once, under a budget, with what did not fit named in the text.
  * `artifacts` is the exit gate. The review card is named on the done frame only when the
    answer ends in a usable `varic-review` block AND this turn read a PATCH: the model's
    own `get_diff` returned one, or (text delivery) the answer names a file whose patch it
    was handed. The file list is never that evidence, and neither is the read at arming.
    The card names only the files whose patch was read, whatever the answer claims.

A Review turn cannot modify the project: no chat turn here has an editing tool at all.
"""

import os
import re
import time

from ninja.errors import HttpError

from llm_core.prompts.chat import REVIEW_MODE_INSTRUCTIONS, REVIEW_MODE_INSTRUCTIONS_INJECTED
from llm_core.tools import diff_text
from plans_core.review import parse_review_fence

from . import api, chat_vendor_rounds, stream_diff
from .models import DevToolsConversation

NAME = 'get_diff'
SPEC = {
    'name': NAME,
    'description': diff_text.DESCRIPTION,
    'input_schema': {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': []},
}

NEEDS_STREAM = (
    "Review reads a workstream's changes — open a workstream chat, or send this without "
    'Review armed.'
)
NO_CHANGES = 'There are no readable changes on this workstream yet — nothing to review.'
UNREADABLE = "Review could not read this workstream's changes, so nothing was reviewed."
NO_FIT = (
    "This workstream's changes are all too large or too binary to review in one turn — not "
    "one file's diff fits. Nothing was reviewed."
)
NO_CONTEXT = '[error] This turn has no workstream to review — get_diff is unavailable here.'
EMPTY = (
    '[empty] {path} has no readable patch in this diff (binary, too large to render, or not '
    'one of the changed files).'
)
NOT_LISTED = (
    "[error] {path} is not one of this workstream's changed files, so there is no patch to "
    'read. Call get_diff with no path for the exact paths.'
)
MOVED = (
    "This workstream's branch moved while Review was reading its changes, so nothing was "
    'reviewed. Send it again.'
)
TRUNCATED = (
    '\n[truncated] This patch is longer than one tool result can carry; the rest was not shown.\n'
)
# Text delivery reads whole patches up front; past this many, the rest are named as left out.
INJECTED_READS = 40
_UNREAD, _MOVED = 'could not be read', 'the branch moved while it was read'
# How much of a path the model sent is ever said back to it.
ECHO = 200


class Review:
    """One armed turn, and its ONE snapshot: `pin` is the head the summary at arming
    resolved to and `files` the paths that summary listed. `read_paths` is the evidence:
    the files whose PATCH this turn was really given -- by the model's own `get_diff`, or
    in the text it was handed."""

    def __init__(self, project, stream, out):
        self.project, self.stream, self.pin = project, stream, out['head_sha']
        self.files = {f['path'] for f in out['files']}
        self.read_paths = set()
        self.injected, self.block = False, ''

    def tail(self) -> str:
        """What rides the end of the newest user message (§6a)."""
        if self.injected:
            return f'{self.block}\n\n{REVIEW_MODE_INSTRUCTIONS_INJECTED}'
        return REVIEW_MODE_INSTRUCTIONS


def _stream_of(project, data):
    """The workstream this send belongs to. An existing conversation's own stream wins
    over the request's `stream_id`, the rule the route itself applies after this."""
    if data.conversation_id is None:
        return api._resolve_stream_or_409(project, data.stream_id)
    try:
        # The route has already checked who may post to it (`conversation_access`).
        conversation = DevToolsConversation.objects.get(id=data.conversation_id, project=project)
    except Exception:  # noqa: BLE001 -- a malformed id is not found, as the route says
        raise HttpError(404, 'Conversation not found')
    api._assert_conversation_writable(conversation)
    return conversation.stream


def arm(project, mode, data, vendor, model=''):
    """The `Review` for this send, None for any other mode, or the 400 that says why there
    is nothing to review. Writes nothing. `model`: the model that will run (a default turn's
    resolved one), so the tool check judges the server that serves it."""
    if mode != 'review':
        return None
    stream = _stream_of(project, data)
    if stream is None:
        raise HttpError(400, NEEDS_STREAM)
    # Fresh, never the pane's 5-minute cache: a review must not start on a stale compare.
    out = stream_diff.summary(project, stream, refresh=True)
    if out['state'] == 'empty':
        raise HttpError(400, NO_CHANGES)
    if out['state'] != 'ready':
        raise HttpError(400, f'{UNREADABLE} {out["detail"]}'.strip())
    review = Review(project, stream, out)
    if vendor and not chat_vendor_rounds.can_tool(project, vendor, model=model):
        review.injected = True
        review.block = _injected_block(review, out)
    return review


def offered(turn_tools, review) -> list:
    """This turn's tools, plus `get_diff` when a review is armed and can be handed one."""
    if review is None or review.injected:
        return turn_tools
    return [*turn_tools, SPEC]


def _hunks(patch: str) -> bool:
    """A patch with something to read in it (the pane's own test for "binary")."""
    return '\n@@' in f'\n{patch}'


def _named(path: str, known) -> str:
    """A path as the diff lists it, from the way a model writes one: backticked, led by
    `./`, or with a unified diff's `a/` `b/` in front."""
    path = path.strip().strip('`\'"').strip()
    while path.startswith('./'):
        path = path[2:]
    if path not in known and path[:2] in ('a/', 'b/') and path[2:] in known:
        path = path[2:]
    return path


def _read(review, path):
    if review is None:
        return NO_CONTEXT, 'error'
    if path is None:
        out = stream_diff.summary(review.project, review.stream)
        if out['head_sha'] and out['head_sha'] != review.pin:
            return diff_text.STALE.format(sha=out['head_sha'][:12]), 'stale'
        return diff_text.summary_text(out), out['state']
    # ONE of the files the pinned summary listed, or nothing is asked of the reader: a
    # folder would come back as every patch under it, and a guess as a read of nothing.
    path = _named(path, review.files) if isinstance(path, str) else str(path)
    if path not in review.files:
        return NOT_LISTED.format(path=path[:ECHO]), 'not-listed'
    try:
        got = stream_diff.file_patch(review.project, review.stream, path)
    except stream_diff.Unavailable as exc:
        return f'[error] {exc}', 'error'
    if got['head_sha'] != review.pin:
        return diff_text.STALE.format(sha=got['head_sha'][:12]), 'stale'
    body = got['patch']
    if not _hunks(body):
        return EMPTY.format(path=path), 'empty'
    review.read_paths.add(path)
    if len(body) > diff_text.PATCH_CHARS:
        body = body[: diff_text.PATCH_CHARS] + TRUNCATED
    base, head = stream_diff.refs(review.stream, review.project)
    return f'--- patch: {path} ({base}...{head}) ---\n{body}', 'patch'


def run(review, args) -> str:
    """`get_diff` as the model calls it. Logs what was asked and how much came back, never
    the patch."""
    started = time.monotonic()
    path = (args or {}).get('path')
    path = None if path is None or (isinstance(path, str) and not path.strip()) else path
    text, kind = _read(review, path)
    api.logger.info(
        'tool %s(%s) → %s in %dms, %d chars',
        NAME,
        'summary' if path is None else f'path={str(path)[:120]}',
        kind,
        int((time.monotonic() - started) * 1000),
        len(text),
    )
    return text


def _injected_cap() -> int:
    """~48k chars is roughly a 12k-token budget. Overridable only so the truncation branch
    is reachable by hand: `VARIC_INJECTED_DIFF_CAP=2000` makes any real diff truncate."""
    try:
        return max(500, int(os.environ.get('VARIC_INJECTED_DIFF_CAP', '48000')))
    except (TypeError, ValueError):
        return 48_000


def _fenced(patch: str) -> str:
    """`patch` in a code block its own lines cannot close: a fence one tick longer than
    the longest run of ticks in it."""
    ticks = '`' * (max([2, *(len(run) for run in re.findall(r'`+', patch))]) + 1)
    return f'{ticks}diff\n{patch}\n{ticks}'


def _injected_block(review, out) -> str:
    """The diff as text for a model that cannot be handed the tool; the paths whose PATCH
    is in it become `review.read_paths`. The summary always; whole-file patches largest
    first, for as long as the budget lasts. What was left out is said in the block, with
    the real reason, because the model is the only one who can carry that into the answer.
    Raises the 400 that says why when not one patch could be included."""
    files = out['files']
    lines = [
        '## The changes you are reviewing',
        '',
        f'Branch `{out["head_ref"]}` against `{out["base_ref"]}` at commit '
        f'{review.pin[:12]} — {len(files)} file(s), +{out["additions"]}/-{out["deletions"]}.',
        '',
    ]
    for f in files:
        lines.append(
            f'- `{f["path"]}` — {f["status"]}, +{f["additions"]}/-{f["deletions"]}'
            + (' (binary)' if f['binary'] else '')
        )
    lines.append('')
    # Largest first: if the budget runs out, it runs out on the files least likely to
    # carry the finding. A binary has no hunk text and is already named in the summary.
    ordered = [
        f['path']
        for f in sorted(files, key=lambda f: f['additions'] + f['deletions'], reverse=True)
        if f['patch_available']
    ]
    cap, used, included, unread = _injected_cap(), 0, [], ''
    left = {'diff budget': ordered[INJECTED_READS:], _UNREAD: [], _MOVED: []}
    for path in ordered[:INJECTED_READS]:
        try:
            got = stream_diff.file_patch(review.project, review.stream, path)
        except stream_diff.Unavailable as exc:
            unread = str(exc)
            left[_UNREAD].append(path)
            continue
        body = got['patch'].strip()
        if got['head_sha'] != review.pin:
            left[_MOVED].append(path)
            continue
        if not _hunks(body):
            continue
        chunk = f'\n### `{path}`\n\n{_fenced(body)}\n'
        if used + len(chunk) > cap:
            left['diff budget'].append(path)
            continue
        lines.append(chunk)
        included.append(path)
        used += len(chunk)
    if not included:
        # Size first: it is the one cause sending again cannot change.
        if left['diff budget'] or not (left[_MOVED] or left[_UNREAD]):
            raise HttpError(400, NO_FIT)
        raise HttpError(400, MOVED if left[_MOVED] else f'{UNREADABLE} {unread}')
    review.read_paths = set(included)
    if out['files_truncated']:
        lines += [
            '',
            '**This file list is itself TRUNCATED** — the workstream changed more files '
            'than can be listed here, and the ones beyond the cap are not named '
            'above. Say so in your answer: you are reviewing a sample of the change, '
            'not the change.',
        ]
    for why, paths in left.items():
        if paths:
            names = ', '.join(f'`{p}`' for p in sorted(paths))
            lines += ['', f'**Not included** ({why}): {names}.']
    if any(left.values()):
        lines.append(
            'Say so in your answer — review only what is above, and do not claim the '
            'change as a whole is fine.'
        )
    return '\n'.join(lines).strip()


def artifacts(review, message, model) -> dict:
    """What a finished Review turn adds to its done frame: `review` (the card), or
    `shape_miss` (the answer did not end in a usable block), or nothing (the block was
    fine and the diff was never read: plain prose, not a review). Nothing is stored; the
    review IS the message."""
    meta, reason = parse_review_fence(message.content)
    if meta is None:
        return {'shape_miss': {'mode': 'review', 'reason': reason, 'model': model}}
    claimed = dict.fromkeys(_named(p, review.read_paths) for p in meta['files_reviewed'])
    read = [p for p in claimed if p in review.read_paths]
    # The tool paths' evidence is the patch reads themselves; text delivery has no call
    # to be evidence of, so there the ANSWER must name a file it was handed.
    if not (read if review.injected else review.read_paths):
        api.logger.info('review %s claimed a review but never read a patch', message.id)
        return {}
    meta['files_reviewed'] = read
    return {'review': {'review_id': str(message.id), **meta}}
