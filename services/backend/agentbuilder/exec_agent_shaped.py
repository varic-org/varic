"""`AgentExec._shaped` — the cloud agent step's declared-shape path, lifted out of
`exec_agent.py` (500-line wall, CONTRIBUTING §3b).

A plain function bound onto the class by `exec_agent.py` (`_shaped = exec_agent_shaped._shaped`),
so every call site and every test keeps saying `self._shaped(...)`. It reaches run_builder's
helpers through `rb` (rb_ns.py) for the reason that module records: the tests patch names on
`run_builder`, and a by-value import would freeze them.
"""

from llm_core.providers.vendor_complete import VendorRefused

from . import agent_vendor, debug_reply, shapes
from .rb_ns import rb

#: The declared field names that carry a shaped step's READABLE text, in the order `output`
#: prefers them. One list rather than two, because the same tuple answers both questions
#: below: which key becomes `output`, and whether the model actually said anything.
#: (KEEP IN LOCKSTEP with orchestrator/workflow_exec_agent_shaped._TEXT_KEYS.)
TEXT_KEYS = ('summary', 'body', 'diagnosis', 'answer')


def _said_nothing(got, declared) -> bool:
    """True when the shape DECLARES text and every one of those fields came back blank.

    An empty declared answer is a shape MISS, not a success, and the retry `_shaped` already
    owns is the right response to it — a model that returned the envelope and no content
    usually fills it on the second ask. It is checked here rather than in `shapes.parse`
    because the contract text tells the model to "still return the shape with empty values"
    when it cannot answer; a parser that then rejected empties would be refusing what it
    asked for. A shape declaring no text field at all (a verdict, a filter) is untouched.

    Only the reply's OWN text counts — `shapes.parse_fields`' scalars. A plain name after a
    `list[]` describes one ITEM of that list (`findings[]` … `summary`), never a key of the
    reply, so a list-shaped step answers with its list, and an empty list is an answer:
    "nothing found". Reading item names here failed every such reply, full or empty.
    """
    scalars = {name for name, _type in shapes.parse_fields(declared)[3]}
    named = [k for k in TEXT_KEYS if k in scalars]
    return bool(named) and not any(str(got.get(k) or '').strip() for k in named)


def _shaped(
    self,
    ctx,
    call,
    model,
    instructions,
    skill_ids,
    declared,
    data,
    images,
    passthrough,
    tools=None,
    vendor=None,
    source_brief='',
    finish=lambda out: out,
):
    """Run a step whose skill DECLARES what it returns, and hold it to that.

    One retry, because a first-pass shape miss is usually a chatty preamble rather than an
    inability — and a second failure is real, so the step FAILS with the model's own words
    instead of passing a paragraph downstream dressed as data.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine.AgentExec._shaped.)

    `tools` is the step's `_Runtime` — catalog tools and the owned sources runtime in one —
    on both branches. `finish` is `agent_sources.finish`'s composer: the two honest fields
    and the reply, the same on every path."""
    # The contract and the source brief travel together: what the step must RETURN and
    # what it may ASK are one system message, so a model told it has three sources is
    # also told the shape that has to name the fourth it could not reach.
    contract = shapes.contract_text(declared)
    if source_brief:
        contract = f'{contract}\n\n{source_brief}'
    bodies = rb._skill_bodies(self.project, skill_ids)
    last = None
    for attempt in (1, 2):
        retry = (
            ''
            if attempt == 1
            else (
                '\n\nYour previous reply did not match the required shape: '
                f'{last}\nReturn ONLY the JSON object described above.'
            )
        )
        try:
            if vendor:
                raw = agent_vendor.run_agent(
                    self.project,
                    vendor,
                    model,
                    instructions,
                    bodies,
                    data,
                    system_extra=contract,
                    user_extra=retry,
                    tools=tools,
                )
            else:
                raw = rb._run_agent(
                    call,
                    model,
                    instructions,
                    bodies,
                    data,
                    images=images,
                    system_extra=contract,
                    user_extra=retry,
                    tools=tools,
                )
        except VendorRefused as exc:
            # Only the vendor call raises this; a refusal must fail the node with
            # its sentence, never degrade into the stub below (B5/R251).
            raise rb.NodeFailure(str(exc), kind='agent') from exc
        except Exception as exc:
            if shapes.parse_fields(declared)[0]:
                # A LIST OF ROWS cannot be degraded: the step after this one repeats over
                # it, and a stub carrying none dies there on a binding error that names
                # the wrong step and hides this sentence. Nothing honest fits the list.
                raise rb.NodeFailure(
                    f'this step could not run — {str(exc)[:300]}', kind='agent'
                ) from exc
            ctx.emit({'kind': 'agent', 'stub': True, 'error': str(exc)[:140]})
            # Through `finish`, as `_free`'s stub is: `not_reached[]` is the run's fact.
            # `declared` rides along so a diagnosis-shaped step degrades into the same
            # fields its reply and its gate bind by name (`debug_reply.degraded`).
            return finish(
                debug_reply.degraded(
                    passthrough, f'Agent step could not run: {str(exc)[:140]}', declared
                )
            )
        try:
            got = shapes.parse(raw, declared)
        except shapes.ShapeError as exc:
            last = str(exc)
            ctx.emit({'kind': 'shape_miss', 'attempt': attempt, 'why': last})
            continue
        if _said_nothing(got, declared):
            last = 'the reply matched the shape but every text field in it was empty'
            ctx.emit({'kind': 'shape_miss', 'attempt': attempt, 'why': last})
            continue
        hydrated = rb._hydrate_named_rows(got, ctx.config)
        ctx.emit(
            {
                'kind': 'agent',
                'model': model,
                'skills': len(skill_ids),
                'shaped': True,
                'attempts': attempt,
                **({'provider': vendor} if vendor else {}),
                **({'hydrated': hydrated} if hydrated else {}),
            }
        )
        # `output` stays for anything reading a step's text; the declared keys sit at the
        # top level so a downstream binding can address them by name.
        return finish(
            {
                **got,
                'agent': True,
                'shaped': True,
                # `diagnosis` and `answer` join the two original text keys: the debug
                # lane's steps bind `{{ investigate.output }}` and the Slack answerer's
                # reply binds the predecessor's text, and a shaped step whose text lives
                # under a name this list does not know renders those bindings blank.
                'output': next((got[k] for k in TEXT_KEYS if str(got.get(k) or '').strip()), ''),
            }
        )
    raise rb.NodeFailure(
        f"this step's skill declares an output shape and the model did not return it, "
        f'twice. Last failure: {last}',
        kind='agent',
    )
