"""AgentExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

from devtools import utility_llm
from llm_core.providers.vendor_complete import VendorRefused

from . import (
    agent_sources,
    agent_vendor,
    debug_reply,
    exec_agent_shaped,
    model_access,
    tool_catalog,
)
from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
    _Runtime,
    _safe_tool_arg,
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .findings import (
    _finding_dict,
)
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
from .workflow.executor import NodeFailure


class AgentExec:
    """Inline LLM agent step. Two modes:
    - input is a PR diff (a `read` pr.diff node upstream): REVIEWER — structured
      findings the gate shows per-item and approve posts as one GitHub review.
    - otherwise free-form text like any agent step."""

    spec = NodeSpec(type='agent')

    def __init__(self, project, github=None):
        self.project = project
        # (connection_id) -> GitHubConnector, for the `read_file` tool. Optional so a
        # bare AgentExec(project) — every existing caller and fixture — still constructs;
        # a step with no tools never touches it.
        self.github = github or (
            lambda cid=None, *, posts_a_review=False: rb._github_connector(
                project, cid, posts_a_review=posts_a_review
            )
        )

    def _tools(self, ctx):
        """The tools this step actually gets, from `cfg.tools`.

        Parsed with `_parse_list` (a JSON string or a real list, same as `cfg.skills`) and
        filtered through the catalog. AN ID THIS BUILD DOES NOT HAVE IS DROPPED — a graph
        authored against a newer build still runs — but the drop is REPORTED, because an
        id silently vanishing is indistinguishable from a tool that ran and found nothing.
        What must never happen is an unknown id being treated as permission for anything."""
        selected = [str(t) for t in _parse_list(ctx.config.get('tools'))]
        if not selected:
            return []
        allowed = tool_catalog.known(selected)
        dropped = [t for t in selected if t not in allowed]
        if dropped:
            ctx.emit(
                {
                    'kind': 'tools_dropped',
                    'ids': [_safe_tool_arg(d, 60) for d in dropped[:10]],
                    'note': 'this build has no such tool — the step ran without it',
                }
            )
        return allowed

    def run(self, ctx):
        instructions = ctx.config.get('instructions') or ''
        skill_ids = _parse_list(ctx.config.get('skills'))
        tool_ids = self._tools(ctx)
        inp = ctx.config.get('input')
        passthrough = inp if isinstance(inp, dict) else {'value': inp}
        diff = inp.get('diff') if isinstance(inp, dict) else None
        # THE SKILL DECIDES, not the input (GENERIC_AGENT_STEPS_PLAN BLOCKER-0). This used
        # to be `bool(diff) and not inp.get('comments')` — inference over a key name, which
        # could not see the one thing that distinguishes two reviewers (their skill) and had
        # already needed a carve-out to stop the comment-fix flow being read as a review.
        # A step reviews because its skill declares it returns findings; a diff alone is
        # just data. `diff` is still required — a reviewer with nothing to read is not one.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.AgentExec.run.)
        declared = rb._skill_returns(self.project, skill_ids)
        reviewing = bool(diff) and rb._declares_findings(declared)
        if diff and not reviewing:
            # A diff arrived and this step is NOT reviewing. Under the old input-sniffing
            # rule it would have. Switching quietly from "review" to "summarise" is exactly
            # the silent substitution this engine refuses elsewhere, so SAY it: the step
            # still runs, and the run panel carries the reason and the fix.
            ctx.emit(
                {
                    'kind': 'not_a_review',
                    'note': 'this step received a diff but no skill declaring '
                    'findings[], so it ran as a free-form step — select a '
                    'review skill on this node to review the diff',
                    'skills_selected': len(skill_ids),
                }
            )
        if tool_ids and reviewing:
            # The review path runs through `review.ClaudeReviewer`, which has its own
            # prompt contract and no tool loop. Selecting tools on a reviewing step is
            # therefore a no-op TODAY — and a silently ignored capability is the exact
            # thing this engine refuses elsewhere, so it is said out loud.
            ctx.emit(
                {
                    'kind': 'tools_unavailable',
                    'tools': tool_ids,
                    'note': 'a step reviewing a diff runs the review layer, which does '
                    'not call tools yet — the tools on this step were not offered',
                }
            )
        # THE STEP'S OWN MODEL, or the project default at the step's tier — on whichever
        # vendor it belongs to (`utility_llm.route`, the one election every utility call
        # makes). A refusal — nothing selected, a vendor not switched on here, a pinned
        # project — fails the step with its sentence before anything is spent.
        nothing_posted = ' Nothing was posted to the PR.' if reviewing else ''
        try:
            route = utility_llm.route(
                self.project,
                rb._resolve_agent_model(
                    ctx.config.get('model'), reviewing=reviewing, project=self.project
                ),
                agent_vendor._SURFACE,
            )
        except VendorRefused as exc:
            raise rb.NodeFailure(f'{exc}{nothing_posted}', kind='agent') from exc
        model = route.model
        if route.provider and not reviewing:
            return self._vendor(
                ctx, route.provider, model, instructions, skill_ids, tool_ids, inp, passthrough,
                declared,
            )  # fmt: skip
        if route.provider:
            # A review is one tool-free answer: the same prompt and parse on any vendor.
            call = model_access.VendorCall(self.project, route.provider, agent_vendor._SURFACE)
        else:
            # How this project pays Anthropic: its key, or (here, tool-free) its subscription.
            call = model_access.ModelCall(self.project)
            if call.kind == model_access.NONE:
                raise rb.NodeFailure(f'{model_access.NO_CREDENTIAL}{nothing_posted}', kind='agent')

        # Review mode: fed a PR diff → structured findings + carry the review target
        # (repo/number/diff) forward so the gate and approve can post one review.
        # A comments-shaped input (diff + inline review comments, from a pr.comments
        # fetch) is NOT a review — fall through to the free-form agent instead.
        if reviewing:
            try:
                result = rb._review_diff(
                    call, model, instructions, rb._skill_bodies(self.project, skill_ids), diff
                )
                findings = [_finding_dict(f) for f in result.findings]
                ctx.emit(
                    {
                        'kind': 'review',
                        'model': model,
                        'findings': len(findings),
                        'skills': len(skill_ids),
                    }
                )
                out = {
                    'summary': result.summary,
                    'findings': findings,
                    'output': result.summary,
                    'review': True,
                    'diff': diff,
                }
                for k in ('repo', 'number'):
                    if isinstance(inp, dict) and inp.get(k) is not None:
                        out[k] = inp[k]
                if not findings:
                    # A clean PR is a RESULT, not a no-op. Say so where the UI can see it.
                    out['note'] = (
                        'The review found no issues on this PR — there is nothing to post.'
                    )
                return out
            except NodeFailure:
                raise
            except VendorRefused as exc:
                # The subscription's own sentence (busy, not connected), whole.
                raise rb.NodeFailure(f'{exc} Nothing was posted to the PR.', kind='agent') from exc
            except Exception as exc:
                # A review that did not happen must never present as a review that found
                # nothing: downstream the gate sees no `findings`, falls through to the
                # generic checkpoint, and a human approves a card of raw JSON believing the
                # PR was reviewed. (`on_failure: 'continue'` still routes it on if a graph
                # asks for that explicitly.)
                ctx.emit({'kind': 'review', 'stub': True, 'error': str(exc)[:140]})
                raise rb.NodeFailure(
                    'the review model could not review this diff — '
                    f'{str(exc)[:140]}. Nothing was posted to the PR.',
                    kind='agent',
                )

        data = rb._summarize(inp, limit=14000)  # room for a PR diff
        images = ctx.config.get('images')
        images = (
            images[:4] if isinstance(images, list) else None
        )  # vision blocks (e.g. Slack screenshots)
        # A skill that declares a shape gets it ENFORCED, not hoped for: the contract goes
        # in the prompt and the reply is parsed, with ONE retry. Without this a skill could
        # say it returns `groups[]` and hand back a paragraph, and the step after it would
        # have nothing to repeat over.
        #
        # `findings[]` is NOT excluded here. It used to be, on the grounds that "findings
        # are the review path's own shape" — but the review path has already returned by
        # this line, so the exclusion could only ever fire where nothing else would honour
        # it. A skill declaring ONLY `findings[]`, on a step with no diff, fell straight
        # through to free text: declared, and silently inert.
        # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.AgentExec.run.)
        shaped = list(declared or [])
        # THE PROJECT'S SOURCES, if this step asked for them (OWNED_MCP_CLIENT §3): the
        # project's rows through the shared resolver into the one owned client, dialled
        # here, before the model. An absent switch reads off, so every step written
        # before it behaves exactly as it did.
        # THE FOURTH KNOWLEDGE INJECTION SITE rides in here: "which source is
        # authoritative for what" is product intent, maintainer-authored and not derivable
        # from the repo, so it is injected rather than configured on the node.
        runtime, unreached, source_brief = (
            agent_sources.for_step(ctx, self.project, tool_ids)
            if agent_sources.wants_sources(ctx.config)
            else (None, [], '')
        )
        # Offered only when something answered: a runtime with no server has nothing to
        # offer, and opening a tool loop for it would spend a turn advertising nothing.
        offered = runtime if runtime is not None and runtime.tools() else None
        tools = (
            _Runtime(self.project, self.github, ctx, tool_ids, offered)
            if (tool_ids or offered is not None)
            else None
        )
        finish = agent_sources.finish(ctx, runtime, unreached)
        try:
            if shaped:
                # SOURCES REACH THE SHAPED PATH TOO, and that is not symmetry for its own
                # sake: the investigate step's output contract IS a declared shape, so a
                # step that declares one would otherwise be the one step in the product
                # that asks for the project's sources and silently never gets them.
                return self._shaped(
                    ctx,
                    call,
                    model,
                    instructions,
                    skill_ids,
                    declared,
                    data,
                    images,
                    passthrough,
                    tools,
                    source_brief=source_brief,
                    finish=finish,
                )
            return self._free(
                ctx,
                call,
                model,
                instructions,
                skill_ids,
                data,
                images,
                passthrough,
                tools,
                tool_ids,
                source_brief,
                finish,
            )
        finally:
            if runtime is not None:
                runtime.close()

    def _free(
        self,
        ctx,
        call,
        model,
        instructions,
        skill_ids,
        data,
        images,
        passthrough,
        tools,
        tool_ids,
        source_brief,
        finish,
    ):
        """The free-form Anthropic step: a tool loop when it has tools or sources, the
        single call otherwise — byte-identical for every step that predates both."""
        try:
            output = rb._run_agent(
                call,
                model,
                instructions,
                rb._skill_bodies(self.project, skill_ids),
                data,
                images=images,
                tools=tools,
                system_extra=source_brief,
            )
            ctx.emit(
                {
                    'kind': 'agent',
                    'model': model,
                    'skills': len(skill_ids),
                    'images': len(images) if images else 0,
                    **({'tools': tool_ids} if tool_ids else {}),
                }
            )
            return finish({'output': output, 'agent': True})
        except VendorRefused as exc:
            # A NAMED refusal is not a transient model error, and it is the one thing the
            # degrade below must not swallow: "the account is out of API credit" is a
            # sentence a person can act on, and burying it in a green stub costs them the
            # only fact that would have fixed it. Same rule the shaped and vendor paths
            # already follow (B5/R251). The lanes stay un-silent because their outcome
            # steps now ROUTE a failure to a step that posts, rather than because every
            # failure is quietly turned into a success.
            raise rb.NodeFailure(str(exc), kind='agent') from exc
        except Exception as exc:
            # NARROWER THAN THE REVIEW BRANCH ON PURPOSE. The Slack lane's `respond` and
            # `summarize` are free-form agent nodes, and an UNRECOGNISED error here is far
            # more likely to be transient than actionable, so this one keeps degrading —
            # but says so in `outputs`, not only in the trace, and now publishes the
            # `output` the steps after it bind.
            # THROUGH `finish` LIKE ANY OTHER OUTPUT: the resolver's `not_reached[]` is a
            # fact about this run, and a reader of a failed step still needs to know which
            # sources were never asked.
            ctx.emit({'kind': 'agent', 'stub': True, 'error': str(exc)[:140]})
            return finish(
                debug_reply.degraded(passthrough, f'Agent step could not run: {str(exc)[:140]}')
            )

    def _vendor(
        self, ctx, provider, model, instructions, skill_ids, tool_ids, inp, passthrough, declared
    ):
        """The lit vendor path, mirroring the node's own contract: same tools, same
        cap (the composite withdraws the catalog inside agent_vendor._tool_loop), same
        sources through the same owned client, same shaped/free-form split, and the
        final text lands in `output`
        exactly as the anthropic path's does. A VendorRefused fails the node with its
        sentence (B5/R251 — the rule exec_classify._vendor_run follows); any other error
        keeps the free-form path's degrade-and-say-so contract (the Slack lane's
        no-silence rule)."""
        data = rb._summarize(inp, limit=14000)
        if ctx.config.get('images'):
            # The vendor HTTP path carries text and tools only. Dropping a declared
            # capability silently is the thing this engine refuses elsewhere: say it.
            ctx.emit(
                {
                    'kind': 'images_unavailable',
                    'note': 'the vendor HTTP path carries text and tools only — '
                    'the images on this step were not attached',
                }
            )
        runtime, unreached, source_brief = (
            agent_sources.for_step(ctx, self.project, tool_ids)
            if agent_sources.wants_sources(ctx.config)
            else (None, [], '')
        )
        offered = runtime if runtime is not None and runtime.tools() else None
        tools = (
            _Runtime(self.project, self.github, ctx, tool_ids, offered)
            if (tool_ids or offered is not None)
            else None
        )
        finish = agent_sources.finish(ctx, runtime, unreached)
        try:
            if list(declared or []):
                return self._shaped(
                    ctx,
                    '',
                    model,
                    instructions,
                    skill_ids,
                    declared,
                    data,
                    None,
                    passthrough,
                    tools,
                    vendor=provider,
                    source_brief=source_brief,
                    finish=finish,
                )
            try:
                output = agent_vendor.run_agent(
                    self.project,
                    provider,
                    model,
                    instructions,
                    rb._skill_bodies(self.project, skill_ids),
                    data,
                    system_extra=source_brief,
                    tools=tools,
                )
            except VendorRefused as exc:
                raise rb.NodeFailure(str(exc), kind='agent') from exc
            except Exception as exc:
                ctx.emit({'kind': 'agent', 'stub': True, 'error': str(exc)[:140]})
                return finish(
                    debug_reply.degraded(passthrough, f'Agent step could not run: {str(exc)[:140]}')
                )
            ctx.emit(
                {
                    'kind': 'agent',
                    'model': model,
                    'provider': provider,
                    'skills': len(skill_ids),
                    **({'tools': tool_ids} if tool_ids else {}),
                }
            )
            return finish({'output': output, 'agent': True})
        finally:
            if runtime is not None:
                runtime.close()

    # The declared-shape path lives in its own module (500-line wall); bound here so
    # call sites and tests keep saying `self._shaped(...)`.
    _shaped = exec_agent_shaped._shaped
