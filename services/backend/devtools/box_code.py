"""Where a chat turn reads the project's code from: its box, or nowhere. The repo lives only
on the box; Varic keeps no copy.

`reader_for(project)` picks once per turn and every code tool, the system prompt's file tree
and the offline prompt rule go through what it returns:

  * `BoxCodeReader` -- the project's box answers over `box_rpc` (boxlink's channel), running
    the same `llm_core.tools` local chat runs, so the model reads the same sentences;
  * `OfflineCodeReader` -- the box has no channel: every code tool returns one
    `[unavailable] Box offline: ...` sentence at once, with no network call, and the turn
    still answers from Knowledge, integrations and databases;
  * `NoBoxCodeReader` -- the project has no box yet: the same honest unavailability, naming
    that no box is connected rather than one being offline.

The tool definitions never change with the reader, so both planes keep advertising one set.
"""

from __future__ import annotations

import json
import logging

import redis
from django.core.cache import cache

from . import box_rpc

log = logging.getLogger('varic.box_code')

ARCHITECTURE_DOC = '.claude/system-architecture.md'
TREE_TTL_S = 24 * 3600
#: Mirrors the executor's own cap: more siblings than this go in several batches.
BATCH_MAX = 8
_CODE_TOOLS = {'read_file': 'read', 'grep_code': 'grep'}


def offline_sentence(box_name: str, why: str = '') -> str:
    why = why or f'{box_name} is not connected to Varic right now.'
    return (
        f'[unavailable] Worker offline: {why} The code cannot be read until {box_name} is back. '
        'Do not guess what it contains; answer from the other sources.'
    )


NO_BOX_SENTENCE = (
    '[unavailable] No worker is connected to this project, so its code cannot be read. '
    'Do not guess what it contains; answer from the other sources.'
)


class NoBoxCodeReader:
    offline = True
    box_name = ''

    def read(self, path):
        return NO_BOX_SENTENCE

    def grep(self, pattern, extension=None, path=None):
        return NO_BOX_SENTENCE

    def tree(self):
        return '[No worker connected: the file tree is unavailable for this project]'

    def prefetch(self, calls):
        pass

    def architecture(self):
        return ''


class OfflineCodeReader:
    offline = True

    def __init__(self, box_name, why=''):
        self.box_name, self.why = box_name, why

    def read(self, path):
        return offline_sentence(self.box_name, self.why)

    def grep(self, pattern, extension=None, path=None):
        return offline_sentence(self.box_name, self.why)

    def tree(self):
        return (
            f'[Worker offline: {self.box_name} is not connected, so the file tree is unavailable]'
        )

    def prefetch(self, calls):
        pass

    def architecture(self):
        return ''


class BoxCodeReader:
    """Every call is one `box_rpc` round-trip, logged there with its latency. A reply that is
    not `ok` is the box's own sentence (a jail refusal, a missing file) handed to the model;
    no answer at all is the offline sentence naming why.

    A box that went away mid-turn (offline, or silent past a deadline) stays gone for the
    rest of the turn: every later call returns the same sentence at once instead of waiting
    out its own deadline. A `busy` box is not gone -- the next call may get through."""

    offline = False

    def __init__(self, box, project):
        self.box, self.box_name, self.project_id = box, box.name, project.id
        self._ready: dict[str, str] = {}
        self._gone = ''

    def _call(self, op, args, timeout=8.0):
        if self._gone:
            return None, self._gone
        try:
            reply = box_rpc.call(self.box, op, {'project_id': self.project_id, **args}, timeout)
        except box_rpc.BoxBusy as exc:
            return None, f'[unavailable] {exc} Try again in a moment.'
        except box_rpc.BoxError as exc:
            self._gone = offline_sentence(self.box_name, str(exc))
            return None, self._gone
        if reply.get('ok'):
            return reply.get('data') or {}, ''
        return None, _refusal(reply)

    @staticmethod
    def _key(op, args):
        return json.dumps([op, args], sort_keys=True)

    def _text(self, op, args):
        ready = self._ready.pop(self._key(op, args), None)
        if ready is not None:
            return ready
        data, err = self._call(op, args)
        return err or str(data.get('text', ''))

    def read(self, path):
        return self._text('read', {'path': path})

    def grep(self, pattern, extension=None, path=None):
        return self._text('grep', {'pattern': pattern, 'extension': extension, 'path': path})

    def prefetch(self, calls):
        """Answer a round's sibling code calls in `batch` round-trips instead of one each.
        The loop still executes the calls in order; each finds its answer here."""
        items = []
        for name, tool_input in calls:
            op = _CODE_TOOLS.get(name)
            if op == 'read':
                items.append({'op': op, 'args': {'path': tool_input.get('path', '')}})
            elif op == 'grep':
                args = {
                    'pattern': tool_input.get('pattern', ''),
                    'extension': tool_input.get('extension'),
                    'path': tool_input.get('path') or None,
                }
                items.append({'op': op, 'args': args})
        if len(items) < 2:
            return
        for start in range(0, len(items), BATCH_MAX):
            chunk = items[start : start + BATCH_MAX]
            data, err = self._call('batch', {'items': chunk}, timeout=8.0)
            results = (data or {}).get('results') or [None] * len(chunk)
            for item, res in zip(chunk, results, strict=False):
                if err:
                    text = err
                elif res and res.get('ok'):
                    text = str((res.get('data') or {}).get('text', ''))
                else:
                    text = _refusal(res or {})
                self._ready[self._key(item['op'], item['args'])] = text

    def _head(self):
        """The checkout's head, asked ONCE per reader (one reader per turn): the tree and
        the architecture doc both key their cache on it."""
        if not hasattr(self, '_head_answer'):
            self._head_answer = self._call('head', {})
        return self._head_answer

    def tree(self):
        """The box's tree, cached on the checkout's head: one `head` round-trip per turn in
        the common case, and a new commit is a new key rather than a stale hit."""
        head, err = self._head()
        if err:
            return err
        key = f'chat-tree:{self.project_id}:{head.get("sha", "")}'
        cached = cache.get(key)
        if cached is not None:
            return cached
        data, err = self._call('tree', {})
        if err:
            return err
        text = str(data.get('text', ''))
        cache.set(key, text, TREE_TTL_S)
        return text

    def architecture(self):
        """The project's own `.claude/system-architecture.md`, cached on the head like the
        tree; '' when the project has none (cached too — a missing doc is the usual case
        and must not cost a round-trip per turn). An offline box is '' as well."""
        head, err = self._head()
        if err:
            return ''
        key = f'chat-arch:{self.project_id}:{head.get("sha", "")}'
        cached = cache.get(key)
        if cached is not None:
            return cached
        text = self._text('read', {'path': ARCHITECTURE_DOC})
        if text.startswith('['):
            text = ''
        cache.set(key, text, TREE_TTL_S)
        return text


def _refusal(reply) -> str:
    error = reply.get('error') or {}
    return f'[error] {error.get("msg") or "The worker could not answer."}'


def reader_for(project):
    """The reader for this turn."""
    box = project.box
    if box is None:
        return NoBoxCodeReader()
    if not box.enabled:
        return OfflineCodeReader(box.name, f'{box.name} is switched off.')
    return BoxCodeReader(box, project) if channel_live(box) else OfflineCodeReader(box.name)


def online(box) -> bool:
    """THE rule for "online" wherever a person reads it -- the picker, Settings › Box, the
    checklist, the runner pane, the ops console. Online means the box can answer now: its
    channel is up. `last_seen_at` (a work poll, coarsened to minutes, trusted for fifteen) kept
    a stopped box "Online" for up to fifteen minutes while the checklist already said offline
    (real box, 2026-09-27). It is only the fallback for when the channel cannot be asked."""
    if box is None or not box.enabled:
        return False
    try:
        return box_rpc.is_online(box)
    except redis.RedisError as exc:
        from datetime import timedelta

        from django.utils import timezone

        from .host_work import HOST_LIVE_S

        log.warning('box channel check failed for box=%s, using last_seen_at: %s', box.id, exc)
        cutoff = timezone.now() - timedelta(seconds=HOST_LIVE_S)
        return bool(box.last_seen_at and box.last_seen_at > cutoff)


def channel_live(box) -> bool:
    """Redis unreachable reads as offline: chat degrades to its other sources rather than
    failing the turn before it starts."""
    try:
        return box_rpc.is_online(box)
    except redis.RedisError as exc:
        log.warning('box channel check failed for box=%s: %s', box.id, exc)
        return False
