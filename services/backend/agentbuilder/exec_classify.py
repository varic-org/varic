"""ClassifyExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

import json

from llm_core.providers.vendor_complete import VendorRefused

from . import model_access
from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .helpers import (
    _parse_list,
)
from .llm import (
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
)
from .rb_ns import rb
from .workflow.executor import RESERVED_EDGE_LABELS, NodeFailure


class ClassifyExec:
    """The generic `llm` classify node. Two shapes, same user-configured options:

    - default (no cfg `items`): ONE label for the node's whole input —
      {'outcome', 'branch'}. Existing workflows keep exactly this behavior.
    - per-item (cfg `items` binds an upstream LIST, e.g. '{{ fetch.comments }}'):
      EVERY item gets one label in a single batch call. Outputs groups / labels /
      reasons / counts / groups_text and emits `branches` = the non-empty labels,
      so the executor fans out and an empty label's lane skips honestly.
      Per-item is opt-in via the explicit `items` binding — sniffing list-ness
      would silently flip today's whole-input classification of a query's rows.
    """

    spec = NodeSpec(type='llm')

    def __init__(self, project):
        self.project = project

    def _call(self):
        """`(call, model)` on the project default's cheap tier, whatever vendor that is —
        or a failed step with the sentence (nothing selected, no credential, a vendor not
        switched on here). A refusal is never routed around onto options[0]: a lane that
        spends would be picked by a guess nobody made."""
        try:
            return model_access.for_call(self.project, '', 'classify')
        except VendorRefused as exc:
            raise NodeFailure(str(exc), kind='agent') from exc

    def run(self, ctx):
        options = _parse_list(ctx.config.get('options'))
        if not options:
            ctx.emit({'kind': 'classify', 'outcome': 'done', 'note': 'no outputs defined'})
            return {'outcome': 'done', 'branch': 'done'}
        if 'items' in ctx.config:
            return self._per_item(ctx, options)

        instruction = ctx.config.get('instructions') or ''
        # Match AgentExec's window (14k): the node that DECIDES whether to spend must
        # not see less context than the node that answers. The default 4k silently
        # re-cut long threads mid-JSON right where the spend decision is made.
        data = rb._summarize(ctx.config.get('input'), limit=14000)
        call, model = self._call()
        try:
            outcome = rb._llm_classify(call, instruction, data, options, model)
            ctx.emit({'kind': 'classify', 'outcome': outcome, 'model': model})
        except VendorRefused as exc:
            # A sentence a person can act on (busy, out of credit) fails the step, never
            # routes on a guess.
            raise NodeFailure(str(exc), kind='agent') from exc
        except Exception as exc:
            outcome = options[0]
            ctx.emit(
                {'kind': 'classify', 'outcome': outcome, 'stub': True, 'error': str(exc)[:140]}
            )
        return {'outcome': outcome, 'branch': outcome}

    def _per_item(self, ctx, options):
        """Batch-label every item. No first-option fallback on errors (unlike the
        single path): downstream lanes route real actions per label, so a guessed
        whole-run outcome would post things nobody decided — fail loudly instead.
        `context` (optional cfg binding) is extra grounding text for the call."""
        # Per-item classify emits its options as `branches` the executor fans out
        # on, so an option named after a reserved routing label would silently
        # misroute. Reject it honestly rather than build proposals nobody can act on.
        reserved = [o for o in options if o in RESERVED_EDGE_LABELS]
        if reserved:
            raise ValueError(
                f'{", ".join(repr(o) for o in RESERVED_EDGE_LABELS)} are reserved '
                f'routing labels — rename this classify option ({", ".join(map(repr, reserved))})'
            )
        items = ctx.config.get('items')
        if isinstance(items, dict) and isinstance(items.get('rows'), list):
            items = items['rows']  # the query node's list convention (mirrors LoopExec)
        if items is None or items == '':
            items = []
        elif not isinstance(items, list):
            items = [items]
        call, model = self._call()
        if not items:
            labels, reasons = [], []
        else:
            try:
                raw = rb._llm_classify_items(
                    call,
                    ctx.config.get('instructions') or '',
                    items,
                    options,
                    ctx.config.get('context') or '',
                    model=model,
                )
            except VendorRefused as exc:
                raise NodeFailure(str(exc), kind='agent') from exc
            labels, reasons = rb._parse_item_labels(raw, len(items), options)
        groups = {o: [] for o in options}  # every label present, in options order
        for item, label, reason in zip(items, labels, reasons):  # noqa: B905
            groups[label].append(
                {**item, 'label': label, 'reason': reason} if isinstance(item, dict) else item
            )
        counts = {o: len(groups[o]) for o in options}
        groups_text = {
            o: '\n'.join(
                '- ' + (it if isinstance(it, str) else json.dumps(it, default=str))
                for it in groups[o]
            )
            for o in options
        }
        branches = [o for o in options if counts[o]]
        ctx.emit(
            {
                'kind': 'classify',
                'model': model,
                'items': len(items),
                'counts': counts,
                'branches': branches,
            }
        )
        # group_order: the option labels as an ordered LIST — jsonb does not
        # preserve dict key order, so consumers must never rely on `groups` order.
        return {
            'labels': labels,
            'reasons': reasons,
            'groups': groups,
            'groups_text': groups_text,
            'counts': counts,
            'branches': branches,
            'group_order': list(options),
            'outcome': ' · '.join(f'{counts[o]} {o}' for o in options if counts[o]) or 'no items',
        }
