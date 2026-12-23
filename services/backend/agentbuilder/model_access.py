"""Who pays for a workflow step's Claude call, and the tool-free call itself.

A project pays one of two ways. An Anthropic API key is spent over the vendor's HTTP API,
exactly as every call site here did before this module. A Claude subscription is not API
access: it runs only through the Claude CLI, which `devtools.subscription_llm` drives for a
project on this computer -- one tool-free answer at a time.

THE KEY WINS WHEN ONE IS STORED, whatever `model_access` says: that is what these call
sites did before (a subscription project was told to add a key, and adding one worked),
and it keeps every hosted project byte for byte where it was. Only a project with no key,
on this computer, set to its subscription, takes the CLI.

WHAT A SUBSCRIPTION CANNOT RUN is refused by name (`refusal`), never run on a key the
project did not store: a step with the project's sources (any tool a person connected),
and anything pinned to another vendor (that branch never reaches this module). A step
whose only tools are the catalog's repository reads runs: the CLI is handed them as
proxies (`StepTools`), exactly as a chat turn is handed its readers.

NO TRANSACTION MAY BE OPEN AROUND `complete`: on a subscription it can wait a minute for a
slot and then for the CLI, and on SQLite an open transaction stops every other write.
"""

from ninja.errors import HttpError

from llm_core import vendor_http
from llm_core.providers.vendor_complete import VendorRefused

from . import metrics, tool_catalog
from .rb_ns import rb

API_KEY, SUBSCRIPTION, NONE = 'api_key', 'subscription', 'none'

#: How long a step waits for one of the subscription's two turns before it fails. A run on
#: a subscription takes one step at a time (`run_builder.run_definition`), so this is the
#: backstop for two runs at once and a person chatting, not for a step's own siblings.
SLOT_WAIT_S = 60

NO_CREDENTIAL = 'No Anthropic key on this project or its workspace — add one in AI providers.'

NEEDS_KEY = (
    '{what} needs an Anthropic API key on this project; it is set to a Claude subscription. '
    'Add an API key in Settings → AI providers to use it.'
)
BUSY = (
    'Your Claude subscription was busy with two other requests for a minute, so this step '
    'did not run. Run it again when they have finished.'
)

_ASK = object()


class StepTools:
    """A step's catalog tools as the CLI mounts them: one proxy per tool, each body the
    step's own runtime — the GitHub connector, never a folder. The runtime keeps the cap
    and refuses past it, so the offer here never changes."""

    def __init__(self, runtime):
        self._runtime = runtime
        self._offer = runtime.schemas()
        self.call_cap = tool_catalog.MAX_TOOL_CALLS_PER_STEP

    @property
    def calls(self):
        return self._runtime.step_calls

    def tools(self):
        return self._offer

    def withdrawn(self, name):  # noqa: ARG002 -- the runtime answers a capped call itself
        return ''

    def call(self, name, args):
        """On one of the harness's worker threads: a connection opened here is closed here."""
        from django.db import connections

        try:
            return self._runtime.call(name, args or {})
        finally:
            connections.close_all()


def subscription_runs(tools) -> bool:
    """Whether a step holding `tools` (its `_Runtime`, or None) is one the subscription
    runs: no tools, or catalog reads alone. Live project sources are not."""
    return tools is None or tools.sources is None


class ModelCall:
    """One project's way of paying for a Claude call. `ModelCall(None, key)` is a bare
    key with no project (the `review_pr` command)."""

    def __init__(self, project, key=_ASK):
        self.project = project
        # Through `rb`: the suite patches `run_builder._anthropic_key`.
        self.key = rb._anthropic_key(project) if key is _ASK else key

    @property
    def kind(self) -> str:
        if self.key:
            return API_KEY
        from devtools import api, local_box

        if (
            self.project is not None
            and local_box.runs_here(self.project)
            and api._spends_subscription(self.project)
        ):
            return SUBSCRIPTION
        return NONE

    def refusal(self, what: str) -> str:
        """Why `what` cannot run on this project's subscription."""
        return NEEDS_KEY.format(what=what)

    def client(self, what: str):
        """The vendor client for a call only a key can make (a tool loop)."""
        if not self.key:
            raise VendorRefused('anthropic', self.refusal(what))
        return vendor_http.anthropic_client(self.key)

    def complete(self, model, system, prompt, *, max_tokens, tools=None):
        """One answer: `(text, tokens_input, tokens_output)`, with the pass written to
        the step it ran in. `max_tokens` bounds the key path only: the CLI takes no such
        limit. `tools` is the subscription path's alone (a step's catalog reads); the key
        path's tool loop is `agent_tools._tool_loop`."""
        if self.key:
            resp = metrics.one_pass(
                vendor_http.stream_message,
                vendor_http.anthropic_client(self.key),
                model,
                max_tokens=max_tokens,
                system=system,
                messages=[{'role': 'user', 'content': prompt}],
            )
            used = metrics.usage_of(resp)
            text = ''.join(b.text for b in resp.content if getattr(b, 'type', '') == 'text')
            return text, used['input_tokens'], used['output_tokens']
        from devtools import subscription_llm

        # Asked HERE and not left to the caller: nothing below checks who the project is.
        if self.kind != SUBSCRIPTION:
            raise VendorRefused('anthropic', NO_CREDENTIAL)
        if not subscription_llm.serves(self.project, model):
            raise VendorRefused('anthropic', self.refusal(f'The model {model}'))
        try:
            text, tin, tout = subscription_llm.complete(
                self.project,
                model,
                prompt,
                system=system,
                wait_s=SLOT_WAIT_S,
                sources=StepTools(tools) if tools is not None else None,
            )
        except HttpError as exc:
            sentence = BUSY if exc.status_code == 429 else str(exc.message)
            raise VendorRefused('anthropic', sentence) from None
        usage = metrics.Usage()
        usage.add_counts(tin, tout)
        # A subscription turn has no price: None, never the API's rate for the same tokens.
        calls = tools.step_calls if tools is not None else 0
        metrics.emit({**usage.event(model, calls=calls), 'cost_usd': None})
        return text, tin, tout


class VendorCall:
    """`ModelCall`'s twin for every other vendor: one tool-free answer on the project's own
    credential for `provider` (`utility_llm.vendor_call`), metered on the step."""

    kind = API_KEY

    def __init__(self, project, provider, surface):
        self.project, self.provider, self.surface = project, provider, surface

    def complete(self, model, system, prompt, *, max_tokens, tools=None):  # noqa: ARG002
        from devtools import utility_llm

        result = utility_llm.vendor_call(
            self.project,
            utility_llm.Route(self.provider, model),
            system,
            prompt,
            max_tokens,
            self.surface,
        )
        usage = metrics.Usage()
        usage.add_counts(
            result.input_tokens,
            result.output_tokens,
            result.cache_read,
            result.cache_write,
            getattr(result, 'cost', None),
        )
        metrics.emit(usage.event(model, provider=self.provider))
        return result.text or '', result.input_tokens, result.output_tokens


def for_call(project, model, surface, tier='cheap'):
    """`(call, model)` for a tool-free step call: `model` (or the project default at `tier`
    when it is '' or a `tier:` token) on the vendor it belongs to. Refuses with
    `VendorRefused` — nothing selected, a dark vendor, a pinned project, no credential —
    never a guess."""
    from devtools import utility_llm

    route = utility_llm.route(project, utility_llm.chosen(project, model, tier), surface)
    if route.provider:
        return VendorCall(project, route.provider, surface), route.model
    call = ModelCall(project)
    if call.kind == NONE:
        raise VendorRefused('anthropic', NO_CREDENTIAL)
    return call, route.model
