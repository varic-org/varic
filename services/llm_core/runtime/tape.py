"""Tapes: deterministic replay of REAL model turns (Slice 5, QM_SLICE_5_TAPES.md).
Rollout idea ported from yc-software/qm's tape system (MIT): record during real
runs (shadow), earn trust by comparing, then serve deterministically in CI.

The seam is the existing one — set_runner_factory's Runner contract
(run_turn / run_completion → TurnResult). This module wraps any runner:

  TapeRecorder(inner, tape_dir)          record every exchange to one JSON per key
  TapeRecorder(..., compare=True)        shadow mode: also log divergence vs tape
  TapeRunner(tape_dir)                   serve mode: replay; a MISS is a HARD FAIL

The honesty rules (QM_SLICE_5_TAPES.md §2) are enforced structurally:
  - a tape is keyed on sha256(system)+sha256(prompt)+model — the same dispatch
    identity the e2e fake uses ("dispatches on the SYSTEM PROMPT, never on call
    order"); change a prompt template and the key changes, so stale tapes MISS
    instead of silently serving yesterday's model against today's prompt;
  - a miss raises TapeMiss naming the key and the re-record command — it never
    falls back to a fake and never skips green;
  - tapes are recorded from real traffic only: this module has no API for
    hand-authoring a record (a fixture easier than reality is the same lie as a
    faked model — preview-real-repo-testing).
  - secrets: oauth_token is an argument, never a recorded field; EVERY recorded
    string is scrubbed of token-shaped strings at write time, including the ones
    nested inside status payloads (edit_file's tool_input carries the raw
    before/after text of a customer file — that field was the one hole an epic
    gate found, and _scrub_deep closes it).

Env activation (the CI serve job; the RECORD half has no driver as of 2026-09-20 —
`e2e_preview_live.py --record-tapes` was the only one and went with preview, see
RERECORD_CMD below):
  VARIC_TAPE_MODE=record|shadow|serve  +  VARIC_TAPE_DIR=<dir>
agent_sdk.get_runner() calls wrap_if_enabled(inner) — a no-op without the env.

Multi-variant keys: a genuinely bimodal fixture (the real model legitimately
answers two ways — measured, not assumed) stores BOTH recordings under one key;
serve replays the first, shadow-compare passes on matching ANY variant.
"""

import hashlib
import json
import os
import re

# This named `infra/scripts/e2e_preview_live.py --real-model --record-tapes` until 2026-09-20,
# when that script went with the preview feature. NOTHING in the repo records tapes today, and
# no tapes are on disk — serve mode has no corpus left to miss. A TapeMiss that prints a command
# which does not exist is worse than one that says so, so it says so: the lane has to be rebuilt
# against a surviving real-model script before this can name a command again.
RERECORD_CMD = (
    'NO RECORDER EXISTS — infra/scripts/e2e_preview_live.py --record-tapes was deleted with the '
    'preview feature (2026-09-20). Write a --record-tapes lane against a surviving real-model '
    'script (infra/scripts/e2e_vendor_product.py or e2e_chat_live.py) first.'
)

_TOKEN_RE = re.compile(
    r'\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}'
    r'|sk-ant-[A-Za-z0-9_-]{20,})\b'
)


class TapeMiss(Exception):
    """Serve-mode lookup failed. NEVER catch-and-fake: the test must fail with
    the re-record instruction (QM_SLICE_5_TAPES.md §3)."""


def _sha(text: str) -> str:
    return hashlib.sha256((text or '').encode('utf-8', 'replace')).hexdigest()


# Kwargs that do NOT change what the model produces, so they stay out of the key:
# callbacks, the credential, and the tape's own plumbing.
_NON_BEHAVIOURAL = frozenset({'on_status', 'on_delta', 'on_progress', 'oauth_token'})


def _opts_digest(opts: dict) -> str:
    """Stable digest of the behaviour-affecting kwargs of one call.

    This is not decoration: `allow_edits=True` registers the edit_file tool for
    that turn, so an edit turn and a read-only turn with the SAME system+prompt
    +model are different model behaviours. Without them in the key one would
    serve the other's recording — a tape that silently lies."""
    # `is None`/`is False`, NOT `not in (None, False)`: 0 == False in Python, so
    # the membership form silently drops a kwarg valued 0 (a future
    # temperature=0 / max_turns=0 would key identically to "absent" — the exact
    # collision this digest exists to prevent).
    live = {
        k: v
        for k, v in (opts or {}).items()
        if k not in _NON_BEHAVIOURAL and v is not None and v is not False
    }
    if not live:
        return ''
    # default=str keeps this total. A kwarg carrying an object with an
    # address-bearing repr would produce a key that differs run to run — which
    # surfaces as a loud TapeMiss ("re-record"), never as a wrong replay.
    # attachments is a NAMED parameter, so the wrappers fold its digest in here
    # explicitly via _with_attachments (see _attachments_digest).
    return _sha(json.dumps(live, sort_keys=True, default=str))[:8]


def tape_key(method: str, system: str, prompt: str, model: str, opts: dict = None) -> str:
    base = f'{method}-{_sha(system)[:12]}-{_sha(prompt)[:12]}-{model}'
    digest = _opts_digest(opts or {})
    return f'{base}-{digest}' if digest else base


def _scrub(text: str) -> str:
    return _TOKEN_RE.sub('***', text or '')


def _scrub_deep(value):
    """Scrub every string ANYWHERE in a nested structure.

    `statuses` carries tool_input dicts, and edit_file's tool_input is
    {'path','search','replace'} — the raw before/after text of a real customer
    file. Scrubbing only the top-level reply left that field as the one
    unscrubbed thing written to a committed tape (epic-gate finding, verified by
    reproduction: a GITHUB_TOKEN in the edited source appeared verbatim in the
    tape while the same string was masked in `text`)."""
    if isinstance(value, str):
        return _scrub(value)
    if isinstance(value, dict):
        return {k: _scrub_deep(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_deep(v) for v in value]
    return value


def _json_safe(value):
    """Keep the value's STRUCTURE when it is JSON-representable; stringify only
    what cannot survive a round-trip. Blanket str() destroyed dicts, which is
    what made replayed statuses undeliverable to their consumers."""
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _attachments_digest(attachments) -> str:
    """Attachments change what the model sees, so they belong in the key. They
    are a NAMED parameter (not **kwargs), so without this they never reached
    _opts_digest and two turns identical except for their image collided —
    the same class of bug as the allow_edits collision."""
    if not attachments:
        return ''
    return _sha(json.dumps(attachments, sort_keys=True, default=str))[:8]


def _with_attachments(kwargs: dict, attachments) -> dict:
    """Key opts = the call's **kwargs plus a digest of its attachments."""
    digest = _attachments_digest(attachments)
    return {**kwargs, 'attachments': digest} if digest else dict(kwargs)


def _path(tape_dir: str, key: str) -> str:
    safe = re.sub(r'[^A-Za-z0-9._-]', '_', key)
    return os.path.join(tape_dir, f'{safe}.json')


def _load(tape_dir: str, key: str):
    path = _path(tape_dir, key)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def _turn_result(rec):
    from ..harnesses.claude.agent_sdk import TurnResult

    # tokens_cached_input is absent on tapes recorded before it existed → None,
    # which the pricing seam reads as "bill all input at the full rate".
    # cost_usd likewise: it is the VENDOR's own number, and dropping it made a
    # replayed turn report no spend at all.
    return TurnResult(
        rec['text'],
        rec.get('tokens_input'),
        rec.get('tokens_output'),
        tokens_cached_input=rec.get('tokens_cached_input'),
        cost_usd=rec.get('cost_usd'),
    )


class _Recording:
    """Capture the callback traffic of one exchange."""

    def __init__(self):
        self.statuses = []
        self.deltas = []

    def on_status(self, orig):
        def hook(*a, **kw):
            # Structure-preserving: the real producer calls
            # on_status(tool_name, tool_input_DICT) (agent_sdk.py PreToolUse
            # hook) and consumers dereference it as a dict (chat.py's
            # _tool_status_text does tool_input.get(...)). str()-ing it made
            # every replayed tool status raise AttributeError on serve.
            self.statuses.append([_json_safe(x) for x in a])
            if orig:
                orig(*a, **kw)

        return hook

    def on_delta(self, orig):
        def hook(chunk, *a, **kw):
            self.deltas.append(str(chunk))
            if orig:
                orig(chunk, *a, **kw)

        return hook


class TapeRecorder:
    """Wraps the REAL runner. Records every exchange; in shadow (compare=True)
    also logs divergence from an existing tape — triage: harness bug, legitimate
    variance (promote to a variant), or stale tape."""

    def __init__(self, inner, tape_dir: str, compare: bool = False):
        self._inner = inner
        self._dir = tape_dir
        self._compare = compare
        os.makedirs(tape_dir, exist_ok=True)

    # ── the Runner contract ────────────────────────────────────────────────
    # **kwargs is load-bearing, not laziness: the real runner's signature grows
    # (allow_edits arrived with §9c) and _LoggedRunner forwards every kwarg
    # untouched. A wrapper that pins today's parameter list turns tomorrow's
    # kwarg into a TypeError on the exact turn a tape exists to capture.
    def run_turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status=None,
        on_delta=None,
        oauth_token=None,
        attachments=None,
        **kwargs,
    ):
        rec = _Recording()
        result = self._inner.run_turn(
            prompt,
            system,
            model,
            project_root,
            tool_call_cap,
            cap_message,
            rec.on_status(on_status),
            rec.on_delta(on_delta),
            oauth_token=oauth_token,
            attachments=attachments,
            **kwargs,
        )
        self._write(
            'run_turn', system, prompt, model, result, rec, _with_attachments(kwargs, attachments)
        )
        return result

    # `on_status` is NAMED here rather than left to **kwargs because it has to be
    # WRAPPED, not just forwarded. This path carries exactly one thing on that channel
    # and it is the image-drop notice ("your screenshot was not sent") — the completion
    # runners' only way to say the attachment did not make it. Recording a fresh empty
    # `_Recording()` here made serve mode silent about it, and a taped test reads
    # silence as "the image was carried". It stays out of the key (_NON_BEHAVIOURAL),
    # so tapes recorded before this replay unchanged.
    def run_completion(
        self, prompt, system, model, oauth_token=None, attachments=None, on_status=None, **kwargs
    ):
        rec = _Recording()
        result = self._inner.run_completion(
            prompt,
            system,
            model,
            oauth_token=oauth_token,
            attachments=attachments,
            on_status=rec.on_status(on_status),
            **kwargs,
        )
        self._write(
            'run_completion',
            system,
            prompt,
            model,
            result,
            rec,
            _with_attachments(kwargs, attachments),
        )
        return result

    # ── recording ──────────────────────────────────────────────────────────
    def _write(self, method, system, prompt, model, result, rec, opts=None):
        key = tape_key(method, system, prompt, model, opts)
        entry = {
            'key': key,
            'method': method,
            'model': model,
            'system_sha': _sha(system),
            'prompt_sha': _sha(prompt),
            'prompt_head': _scrub((prompt or '')[:200]),
            'text': _scrub(result.text),
            'tokens_input': result.tokens_input,
            'tokens_output': result.tokens_output,
            'tokens_cached_input': getattr(result, 'tokens_cached_input', None),
            'cost_usd': getattr(result, 'cost_usd', None),
            'statuses': _scrub_deep(rec.statuses),
            'deltas': [_scrub(d) for d in rec.deltas],
        }
        existing = _load(self._dir, key)
        if self._compare and existing:
            texts = [v['text'] for v in existing.get('variants', [existing])]
            if entry['text'] not in texts:
                print(
                    f'[tape] SHADOW DIVERGENCE key={key}: live text differs from '
                    f'{len(texts)} recorded variant(s) — triage: harness bug, '
                    f'legitimate variance (promote to variant), or stale tape.',
                    flush=True,
                )
                existing.setdefault('divergences', 0)
                existing['divergences'] += 1
                self._dump(key, existing)
                return
        self._dump(key, entry if not existing else self._merge(existing, entry))

    def _merge(self, existing, entry):
        # Re-recording the same key: keep it single unless texts differ, in which
        # case both variants are preserved (the bimodal-fixture case).
        variants = existing.get('variants', [existing])
        if entry['text'] not in [v['text'] for v in variants]:
            return {
                'key': entry['key'],
                'method': entry['method'],
                'model': entry['model'],
                'variants': variants + [entry],
            }
        return existing

    def _dump(self, key, obj):
        with open(_path(self._dir, key), 'w') as f:
            json.dump(obj, f, indent=1, ensure_ascii=False)


class TapeRunner:
    """Serve mode: the offline test runner. Replays recorded status/delta traffic
    and returns the recorded TurnResult. A miss is a loud failure, never a skip."""

    def __init__(self, tape_dir: str):
        self._dir = tape_dir

    def _serve(self, method, system, prompt, model, on_status=None, on_delta=None, opts=None):
        key = tape_key(method, system, prompt, model, opts)
        obj = _load(self._dir, key)
        if obj is None:
            raise TapeMiss(
                f'no tape for {key} (prompt template, system prompt, or model '
                f'changed — that is the invalidation working). Re-record:\n'
                f'    {RERECORD_CMD}'
            )
        rec = obj.get('variants', [obj])[0]
        for args in rec.get('statuses', []):
            if on_status:
                on_status(*args)
        for chunk in rec.get('deltas', []) or ([rec['text']] if on_delta else []):
            if on_delta:
                on_delta(chunk)
        return _turn_result(rec)

    def run_turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status=None,
        on_delta=None,
        oauth_token=None,
        attachments=None,
        **kwargs,
    ):
        return self._serve(
            'run_turn',
            system,
            prompt,
            model,
            on_status,
            on_delta,
            _with_attachments(kwargs, attachments),
        )

    def run_completion(
        self, prompt, system, model, oauth_token=None, attachments=None, on_status=None, **kwargs
    ):
        return self._serve(
            'run_completion',
            system,
            prompt,
            model,
            on_status,
            opts=_with_attachments(kwargs, attachments),
        )


def wrap_if_enabled(inner):
    """Env-gated activation — a no-op unless VARIC_TAPE_MODE is set, so the
    default path through agent_sdk.get_runner() is byte-identical to before."""
    mode = os.environ.get('VARIC_TAPE_MODE', '')
    if not mode:
        return inner
    tape_dir = os.environ.get('VARIC_TAPE_DIR') or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'tapes'
    )
    if mode == 'record':
        return TapeRecorder(inner, tape_dir)
    if mode == 'shadow':
        return TapeRecorder(inner, tape_dir, compare=True)
    if mode == 'serve':
        return TapeRunner(tape_dir)
    raise ValueError(f'VARIC_TAPE_MODE={mode!r} — expected record|shadow|serve')
