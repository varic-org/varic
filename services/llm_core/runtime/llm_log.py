"""[llm] transparency log (R34) — every model exchange printed to the orchestrator's
stdout (errors: stderr), one physical line at a time, each prefixed '[llm] '.

The desktop shell re-sources these lines into the Debug drawer's `llm` source
(apps/desktop/main.js forwardLog strips the prefix); the per-LINE prefix is
mandatory because the supervisor splits chunks on newlines (supervisor.js Child._log).

Format (designer spec, plain text):
  → #a3f twin-draw · claude-sonnet (anthropic) · sending 12,410 chars
    │ <prompt body lines>
    │ … 214 lines omitted — full text in log file …
  … #a3f twin-draw · still generating · 2m 10s · 15,320 chars     (every ~30s)
  ← #a3f twin-draw · ok · 14.2s · 8,102 chars
  ← #b12 twin-gate · gemini-3-pro (google) · FAILED · 2.1s · TimeoutError   (stderr)

The MODEL AND ITS VENDOR ride the two lines a reader reaches for (E8): the send, and
the failure. A run that spends someone's Google key and dies must say so on the line
that reports the death — "FAILED · TimeoutError" names neither the model nor whose
money it was.

Bodies are SCRUBBED before emit (agent_sdk.scrub_text — token-shaped material →
[redacted]) and excerpted head+tail (6+2 lines, 500 chars/line). VARIC_DEBUG
truthy ⇒ full bodies, no cut. Privacy: purpose 'chat' logs bodies ONLY under
VARIC_DEBUG; twin-* purposes always log (excerpted). Attachments never emit
bytes — an image block becomes '[image N KB]'.
"""

import itertools
import os
import sys
import threading
import time

_PREFIX = '[llm] '
_BODY_PREFIX = '  │ '
_HEAD_LINES = 6
_TAIL_LINES = 2
_LINE_CAP = 500
_PROGRESS_EVERY_S = 30

_lock = threading.Lock()
# Counter (not per-call random): consecutive exchanges get distinct ids even when
# minted in the same clock tick; the random seed just de-correlates restarts.
_ids = itertools.count(int.from_bytes(os.urandom(2), 'big'))


def debug_enabled() -> bool:
    return bool(os.environ.get('VARIC_DEBUG'))


def next_pair_id() -> str:
    with _lock:
        return format(next(_ids) & 0xFFF, '03x')


def model_label(model) -> str:
    """'claude-sonnet-4-6' → 'claude-sonnet' — the short family label the drawer shows."""
    if not model:
        return '?'
    parts = str(model).split('-')
    while parts and parts[-1].isdigit():
        parts.pop()
    return '-'.join(parts) or '?'


def model_line(model) -> str:
    """The header's model field: family label + the VENDOR whose money it spends.

    E8 — "name the model you ran" used to stop at chat. R108 makes the composer state
    the concrete model for a chat send; every other model-bearing surface in the
    orchestrator (preview's twin-draw / twin-gate / route / code-edit / snapshot-edit,
    the rulebook scan, workflow steps) named its model only as this family label, which
    is exactly the part that does NOT distinguish vendors: `gemini-3` and `gpt-5` are
    families, and which credential just got spent is the thing a user is owed. So the
    provider rides here, on the ONE line every one of those surfaces already prints.

    Unknown/uncataloged ids degrade to the bare label rather than guessing a vendor —
    a BYO id is a legitimate state (R127) and inventing 'anthropic' for it would be the
    same lie this line exists to stop."""
    label = model_label(model)
    try:
        from ..catalog import model_catalog_gen as _catalog

        provider = _catalog.provider_for(model) if model else ''
    except Exception:  # noqa: BLE001 — the log may never break the call
        provider = ''
    return f'{label} ({provider})' if provider else label


def _fmt_chars(n) -> str:
    return f'{int(n):,} chars'


def _fmt_elapsed(s) -> str:
    if s < 60:
        return f'{s:.1f}s'
    m, sec = divmod(int(s), 60)
    return f'{m}m {sec}s'


def _scrub(text: str) -> str:
    from ..harnesses.claude import agent_sdk  # lazy — agent_sdk imports this module at top level

    return agent_sdk.scrub_text(text)


def _body_lines(text) -> list:
    lines = _scrub(text or '').split('\n')
    if debug_enabled():
        return [_BODY_PREFIX + ln for ln in lines]  # full bodies, no cut
    capped = [ln if len(ln) <= _LINE_CAP else ln[:_LINE_CAP] + '…' for ln in lines]
    if len(capped) <= _HEAD_LINES + _TAIL_LINES:
        return [_BODY_PREFIX + ln for ln in capped]
    omitted = len(capped) - _HEAD_LINES - _TAIL_LINES
    return (
        [_BODY_PREFIX + ln for ln in capped[:_HEAD_LINES]]
        + [f'{_BODY_PREFIX}… {omitted} lines omitted — full text in log file …']
        + [_BODY_PREFIX + ln for ln in capped[-_TAIL_LINES:]]
    )


def _attachment_lines(attachments) -> list:
    """One marker line per content block — size only, NEVER the bytes (hard invariant)."""
    out = []
    for block in attachments or []:
        if not isinstance(block, dict):
            continue
        src = block.get('source')
        data = src.get('data') if isinstance(src, dict) else None
        kb = int(len(data) * 3 / 4 / 1024) if isinstance(data, str) else 0
        kind = 'image' if block.get('type') == 'image' else 'attachment'
        out.append(f'{_BODY_PREFIX}[{kind} {kb} KB]')
    return out


def _bodies_allowed(purpose) -> bool:
    """twin-* purposes always log (excerpted) bodies — they carry the app's own rendered
    look, not conversation content. Everything else (chat, rulebook, workflow, summary,
    unknown future tags) is debug-only: headers always, bodies under VARIC_DEBUG."""
    return debug_enabled() or str(purpose).startswith('twin-')


def _emit(lines, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    with _lock:
        for ln in lines:
            print(_PREFIX + ln, file=stream, flush=True)


class Exchange:
    """One send→reply pair. Constructing it emits the '→' header (+ scrubbed body);
    ok()/failed() close it; progress() emits the throttled '…' line. Logging must
    never break a live completion — every emission is best-effort."""

    def __init__(self, purpose, model, prompt, attachments=None):
        self.id = next_pair_id()
        self.purpose = purpose
        self._model = model
        self._t0 = time.monotonic()
        self._last_progress = self._t0
        try:
            lines = [
                f'→ #{self.id} {purpose} · {model_line(model)} · '
                f'sending {_fmt_chars(len(prompt or ""))}'
            ]
            if _bodies_allowed(purpose):
                lines += _body_lines(prompt)
                lines += _attachment_lines(attachments)
            _emit(lines)
        except Exception:  # noqa: BLE001 — the log may never break the call
            pass

    def progress(self, elapsed_s, chars) -> None:
        try:
            now = time.monotonic()
            if now - self._last_progress < _PROGRESS_EVERY_S:
                return
            self._last_progress = now
            _emit(
                [
                    f'… #{self.id} {self.purpose} · still generating · '
                    f'{_fmt_elapsed(elapsed_s)} · {_fmt_chars(chars)}'
                ]
            )
        except Exception:  # noqa: BLE001
            pass

    def ok(self, text) -> None:
        try:
            elapsed = time.monotonic() - self._t0
            lines = [
                f'← #{self.id} {self.purpose} · ok · {_fmt_elapsed(elapsed)} · '
                f'{_fmt_chars(len(text or ""))}'
            ]
            if _bodies_allowed(self.purpose):
                lines += _body_lines(text)
            _emit(lines)
        except Exception:  # noqa: BLE001
            pass

    def failed(self, exc) -> None:
        try:
            elapsed = time.monotonic() - self._t0
            _emit(
                [
                    f'← #{self.id} {self.purpose} · {model_line(self._model)} · FAILED · '
                    f'{_fmt_elapsed(elapsed)} · {type(exc).__name__}'
                ],
                err=True,
            )
        except Exception:  # noqa: BLE001
            pass
