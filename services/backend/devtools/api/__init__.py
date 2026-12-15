"""The devtools API router, its shared surface, and the modules the routes live in.

The 135 endpoints were split out of this file by bounded context (2026-08-21). What
stays here is what more than one context needs, plus the pieces that cannot move:

  * `router` — every split module opens with `router = api.router`, so importing it
    registers its routes. The imports at the BOTTOM of this file are that mechanism;
    they are not decorative, and their order is the route-registration order.
  * the auth classes and `CONTRACT_VERSION`/`NextJobOut`, which route decorators read
    at IMPORT time and so cannot be reached through a module attribute.
  * the handful of helpers the test suite monkeypatches as `devtools.api.<name>`
    (`_validate_github_token`, `_credentials_valid`, ...). A
    by-value import elsewhere would freeze them at import time and defeat the patch,
    which is why every shared helper is reached through its defining MODULE instead.
"""

import logging
import os
import re
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import HttpBearer, SessionAuth

from ..credresolve import anthropic_key_for
from ..logstore import get_log_store  # noqa: F401  (siblings reach it as api.get_log_store)
from ..models import Project, RunnerToken
from ..schemas import RunnerInstanceOut  # noqa: F401  (siblings reach it as api.RunnerInstanceOut)
from .credential_source import (  # noqa: F401  (siblings reach it as api._anthropic_source)
    anthropic_source as _anthropic_source,
)

logger = logging.getLogger('varic.devtools')


# The runner↔control-plane contract version. Bump on any breaking change to the
# runner-facing endpoints; carried on the claim (NextJobOut) so a future client can
# detect skew against what it was built for (M4).
# v2 (M7 Phase 5a): RunnerCredentialsOut gained auth_mode + oauth_token. The fields
# are additive+defaulted (auth_mode defaults 'api_key'), so the cloud path is
# byte-unchanged; the bump records that a subscription-auth shape now exists.
# v3 (Streams): the runner-facing merge-op lifecycle (next-merge-op / merge-op-result,
# MergeOpOut/MergeOpResult) + per-stream base_branch on the claim.
#
# THIS IS THE **CLOUD** COUNTER, and it is INDEPENDENT of the same-named constant in
# orchestrator/schemas.py (the SHELL counter, currently 15). They version different
# things: this one versions varic.ai's runner-facing HTTP surface; that one is the
# desktop OTA version ceiling (apps/desktop/main.js:SHELL_CONTRACT_VERSION +
# infra/scripts/release-ui.mjs must match IT, not this). Ratified as two counters on
# 2026-08-12 — do NOT "fix" the difference by forcing the integers equal. What must
# hold between the two planes is response-SHAPE compatibility, asserted directly by
# orchestrator/conformance/test_conformance_parity.py::ResponseShapeParity (in preflight).
# Rationale + bump rules: docs/CONTRACT.md §Versioning policy.
CONTRACT_VERSION = 3


# CSRF ON. The browser attaches the session cookie to cross-site requests, so
# without this any page on the internet could drive a signed-in user's mutations —
# including PATCH /projects/{id}/ {visibility:'team', team_id:<attacker's team>},
# which would hand their project to a workspace they've never seen. Runner and host
# integrations authenticate with bearer tokens (RunnerTokenAuth/WorkerHostAuth), not
# sessions, so they are unaffected by this.
devtools_auth = SessionAuth()


router = Router(auth=devtools_auth)


# last_seen_at is a write on the poll path, so it is coarsened (the ExtensionTokenAuth
# pattern): it answers "is this customer-machine runner alive" — input to the extension
# accept path's runner_offline warning — not "when exactly was the last call".
_RUNNER_SEEN_GRANULARITY = timedelta(minutes=5)


class RunnerTokenAuth(HttpBearer):
    def authenticate(self, request, token):
        from .. import local_box, this_computer

        try:
            # The project's, so the team's: it lives with the project, never with whoever made it.
            # A deleted project's token still opens until its unit is down (purge destroys it);
            # the claim routes refuse a deleted project work on their own.
            rt = (
                RunnerToken.objects.select_related('project__owner', 'project__box')
                .filter(project__workspace__isnull=False)
                .get(token=token)
            )
        except RunnerToken.DoesNotExist:
            return None
        now = timezone.now()
        # A runner on this computer is what its pane and checklist report on, live.
        here = local_box.runs_here(rt.project)
        every = local_box.RUNNER_SEEN_EVERY if here else _RUNNER_SEEN_GRANULARITY
        if rt.last_seen_at is None or rt.last_seen_at < now - every:
            RunnerToken.objects.filter(pk=rt.pk).update(last_seen_at=now)
        this_computer.act_for(rt.project)  # its project's workspace's keys, whichever is viewed
        return rt


# The ONE Schema that did not move to devtools/schemas/: it defaults contract_version to
# CONTRACT_VERSION above, and that constant is pinned to THIS file by docs/CONTRACT.md and by
# ContractVersionAxes in orchestrator/conformance/test_conformance_mirror.py. Moving the schema means
# moving the constant (or importing api from schemas — a cycle): a contract change dressed up
# as a file split. It follows the constant, whenever the constant moves.
class NextJobOut(Schema):
    job_id: int
    ticket_id: str
    job_ids: list[int]
    ticket_ids: list[str]
    run_id: int
    base_branch: str | None = None  # shared base branch for the whole run-all drain
    intelligence_level: str = 'low'  # DEPRECATED tier driving runner model selection (PR 1); superseded by `harness`, kept for older runners
    # Resolved harness snapshot ({name, worker_model, review_model, premap_enabled,
    # arch_review_enabled, agent_models}) — the runner's model-selection contract.
    # None ⇒ older control plane / unseeded builtins → runner falls back to
    # intelligence_level. Additive/defaulted — no CONTRACT_VERSION bump.
    harness: dict | None = None
    execution_mode: str = (
        'cloud'  # snapshot of project's delivery host (cloud|local); drives runner local-delivery
    )
    reasoningbank_mode: str = 'off'  # snapshot of EFFECTIVE ReasoningBank mode (off|shadow|on); drives recall/capture/inject. Default off = back-compat-safe
    delivery_mode: str = 'pr'  # snapshot of the project's delivery_mode (pr|branch); drives whether the runner opens a PR after pushing. Default pr = back-compat-safe
    delivery_base_branch: str = ''  # R11: the branch a coding-agent node forks off / opens its PR into. '' ⇒ the repo default. Additive/defaulted — no CONTRACT_VERSION bump.
    ticket_titles: list[
        str
    ] = []  # human-readable ticket titles, parallel to ticket_ids (same order) — drives the runner's conventional branch/PR naming. Additive/defaulted — no CONTRACT_VERSION bump.
    # §2.5 recall-tag successor. stream_name = the claimed Stream's user-given name ('' for
    # the General lane); domain_tag = the claimed tickets' computed domain bucket ('' until a
    # run has stamped one). The runner slugifies stream_name and tags recalled lessons
    # domain_tag-first-else-stream-slug. Additive/defaulted — no CONTRACT_VERSION bump
    # (exactly the ticket_titles precedent).
    stream_name: str = ''
    domain_tag: str = ''
    # §2.4 injection surface 3: the project's blessed product-intent block, RENDERED HERE
    # at claim and shipped in the payload — same pattern as the rulebook block, so the
    # runner stays dumb and never fetches knowledge itself. '' when the KB is empty.
    # Additive/defaulted — no CONTRACT_VERSION bump (the ticket_titles precedent).
    knowledge_block: str = ''
    # §7 (chat modes v1 slice 2): the plan a human APPROVED when they pressed Build,
    # rendered here at claim as a self-headed block and injected by the runner verbatim
    # beside knowledge_block. '' when the batch was not built from a plan (the common
    # case), when provenance does not verify, or when the batch spans two plans.
    # Additive/defaulted — no CONTRACT_VERSION bump (the knowledge_block precedent), and
    # deliberately a PAYLOAD field rather than a new field on the frozen ticket schemas.
    plan_block: str = ''
    # FB-27/FB-30: the claimed lane's work branch is a ref the USER owns — attach the worktree
    # WITHOUT `-B` (which would rewind it), never rebase it, deliver by PR. Additive/defaulted,
    # but unlike the fields above this one is NOT safe to ignore, so the control plane never
    # sends it to a runner that hasn't advertised `user-branch` (see _runner_caps).
    base_branch_is_user_owned: bool = False
    # The app's OWN environment (the per-project env-var UI), carried to the RUN.
    #
    # Twin of the orchestrator field of the same name, and this plane is the one that
    # needed it: on a local run the runner copies the user's repo-root env files into the
    # worktree (R148), but on CLOUD there is no user checkout to copy from — `app_env`
    # reached the preview boot only, so a project could configure its credentials and
    # have every run still fail to authenticate with nothing saying
    # why. Additive/defaulted — no CONTRACT_VERSION bump (the knowledge_block precedent).
    app_env: dict = {}
    # The control plane's OWN description for the PR the runner is about to open, APPENDED
    # after the runner's ticket bullets (never substituted for them). Today one producer:
    # the Chrome-extension arc, whose §3.3 audit body is the only verification v1 has on
    # this plane. '' for every ordinary claim, which is byte-for-byte today's PR body.
    # Additive/defaulted — no CONTRACT_VERSION bump (the ticket_titles precedent); an older
    # runner never reads the key, and a runner newer than its control plane gets '' and
    # behaves exactly as before.
    audit_body: str = ''
    # FB-5 Phase 3 D5: the project's `pr_title_template`, ALREADY RENDERED here. The runner
    # gets a finished string and never learns the template language — it has neither the
    # variables nor any reason to hold a third copy of rules that exist twice already.
    # '' for every project that never set a template, which is byte-for-byte today's title.
    # Additive/defaulted — no CONTRACT_VERSION bump (the ticket_titles precedent); an older
    # runner never reads the key, and a runner newer than its control plane gets '' and
    # composes its own. The SHELL trio DOES bump: the bundled orchestrator must serve it.
    pr_title: str = ''
    contract_version: int = (
        CONTRACT_VERSION  # runner↔control-plane contract version (skew detection, M4)
    )


# ── Helpers ───────────────────────────────────────────────────────────────────

_SAFE_ID = re.compile(r'^[A-Za-z0-9_-]+$')


def _validate_id(value: str, label: str) -> None:
    if not _SAFE_ID.match(value):
        raise HttpError(400, f'Invalid {label}: only alphanumeric, hyphen, underscore allowed')


def get_project_or_404(request, project_id: int):
    try:
        return (
            Project.objects.select_related('workspace', 'owner')
            .filter(
                Project.access_q(request.user),
            )
            .distinct()
            .get(id=project_id)
        )
    except Project.DoesNotExist:
        raise HttpError(404, 'Project not found')


def owned_q(user, prefix: str = ''):
    """`Project.access_q` narrowed to who may manage the project: its owner, or an admin of its
    workspace, so a project whose owner left is never orphaned. An owner who is no longer an
    ACTIVE member reaches nothing, and soft delete rides in with it. One `.filter()` call: the
    role reads the same membership row access_q matched. The one rule every owner-only lookup
    (here and agentbuilder's) filters on."""
    return Project.access_q(user, prefix) & (
        Q(**{f'{prefix}owner': user})
        | Q(**{f'{prefix}workspace__memberships__role__in': api_core_projects.ADMIN_ROLES})
    )


def get_owned_project_or_404(request, project_id: int):
    """Owner-only lookup for sharing, credentials, and destructive settings. 404, like any
    project the caller cannot reach: tenant boundaries stay opaque."""
    try:
        return (
            Project.objects.select_related('workspace', 'owner')
            .filter(owned_q(request.user))
            .distinct()
            .get(id=project_id)
        )
    except Project.DoesNotExist:
        raise HttpError(404, 'Project not found')


class BatchProblemError(HttpError):
    """One reason a batch would be refused, addressed to a FIELD OF ONE TICKET rather than to
    the batch as a whole.

    Still an HttpError with the same status and the same message it always raised, so every
    existing caller and test sees no change. The extra attributes are what let the pre-flight
    validator (`_batch_problems`) point at the offending chip in the drafts UI instead of
    printing one sentence under the button after the user has already pressed it.

    Twin of orchestrator/queue/__init__.py:BatchProblem."""

    kind = 'invalid'

    def __init__(
        self, message, *, kind=None, ticket_index=None, field='prerequisites', value='', status=400
    ):
        super().__init__(status, message)
        if kind:
            self.kind = kind
        self.ticket_index = ticket_index
        self.field = field
        self.value = value

    def as_dict(self) -> dict:
        return {
            'ticket_index': self.ticket_index,
            'field': self.field,
            'value': self.value,
            'message': self.message,
            'kind': self.kind,
        }


def _resolve_anthropic_key(project) -> str:
    """The Anthropic API key for a project-scoped LLM call: the project's OWN credential —
    its Integrations connection, or (until the columns retire) the key still in Settings, in
    the one order `credresolve` gives every path — then its workspace's. Raises a clean 400
    when there is none. Resolve this BEFORE opening a StreamingHttpResponse so the failure is a
    real HTTP status, not a mid-stream crash.

    NO DEPLOYMENT KEY, ON ANY PLANE (R577, Ashwani 2026-10-19: "My key should not be used
    from any user"). A key in this process's environment is the operator's, and it never
    pays for a project: chat, chat-stream, extract, streams and consul all bill here."""
    from .. import local_box

    here = local_box.runs_here(project)
    key = anthropic_key_for(project)
    if not key:
        no_key = 'No Anthropic API key set for this project. Add one in Settings → AI providers.'
        raise HttpError(400, local_box.needs_api_key(project, 'This', no_key) if here else no_key)
    return key


def _voice_token_auth(request):
    """Interim shared-secret for clients without a varic.ai session (the desktop app, whose
    in-memory cookie is wiped on restart). The desktop orchestrator injects X-Voice-Token;
    a match authorizes the call. Web keeps using its session. Shared secret = extractable from
    the shipped app, so it only stops casual abuse. TODO: signed-request scheme — see docs/TODO.md."""
    expected = os.environ.get('VOICE_TOKEN')
    if expected and request.headers.get('X-Voice-Token') == expected:
        return True
    return None


# The split modules. Imported LAST: each opens with `router = api.router`, so the
# import is what registers its routes, and THIS ORDER IS THE ROUTE-REGISTRATION
# ORDER. `isort: off` because alphabetising it would silently reorder the route
# table; the shared-helper modules come first, then the route modules in the order
# their first route was declared in when they all lived in this file.
# isort: off

from . import chat_input as api_chat_input  # noqa: E402, F401
from . import chat_modes as api_chat_modes  # noqa: E402, F401
from . import chat_tools as api_chat_tools  # noqa: E402, F401
from . import core_accounts as api_core_accounts  # noqa: E402, F401
from . import core_chat as api_core_chat  # noqa: E402, F401
from . import core_credentials as api_core_credentials  # noqa: E402, F401
from . import core_harness as api_core_harness  # noqa: E402, F401
from . import core_projects as api_core_projects  # noqa: E402, F401
from . import core_rulebook as api_core_rulebook  # noqa: E402, F401
from . import core_runner as api_core_runner  # noqa: E402, F401
from . import core_streams as api_core_streams  # noqa: E402, F401
from . import core_tickets as api_core_tickets  # noqa: E402, F401
from . import extract_prompts as api_extract_prompts  # noqa: E402, F401
from . import runner_payload as api_runner_payload  # noqa: E402, F401
from . import auth as api_auth  # noqa: E402, F401
from . import tickets_batch as api_tickets_batch  # noqa: E402, F401
from . import tickets as api_tickets  # noqa: E402, F401
from . import streams as api_streams  # noqa: E402, F401
from . import streams_adopt as api_streams_adopt  # noqa: E402, F401
from . import delivery as api_delivery  # noqa: E402, F401
from . import deliver_as as api_deliver_as  # noqa: E402, F401
from . import projects as api_projects  # noqa: E402, F401
from . import conversations as api_conversations  # noqa: E402, F401
from . import workspaces as api_workspaces  # noqa: E402, F401
from . import runner_claim as api_runner_claim  # noqa: E402, F401
from . import runner_merge as api_runner_merge  # noqa: E402, F401
from . import runner_jobs as api_runner_jobs  # noqa: E402, F401
from . import attachments as api_attachments  # noqa: E402, F401
from . import chat_stream as api_chat_stream  # noqa: E402, F401
from . import chat_projects as api_chat_projects  # noqa: E402, F401
from . import harnesses as api_harnesses  # noqa: E402, F401
from . import members as api_members  # noqa: E402, F401
from . import knowledge as api_knowledge  # noqa: E402, F401
from . import credentials as api_credentials  # noqa: E402, F401
from . import runner_host as api_runner_host  # noqa: E402, F401
from . import provision as api_provision  # noqa: E402, F401
from . import rulebook as api_rulebook  # noqa: E402, F401
from . import setup_recipe as api_setup_recipe  # noqa: E402, F401
from . import plans as api_plans  # noqa: E402, F401
from . import runner_scan as api_runner_scan  # noqa: E402, F401
from . import runner_lessons as api_runner_lessons  # noqa: E402, F401
from . import runner_assets as api_runner_assets  # noqa: E402, F401
from . import extract as api_extract  # noqa: E402, F401
from . import extract_create as api_extract_create  # noqa: E402, F401
from . import chat_messages as api_chat_messages  # noqa: E402, F401
from . import consul as api_consul  # noqa: E402, F401
from . import feedback as api_feedback  # noqa: E402, F401
from . import extension_assets as api_extension_assets  # noqa: E402, F401
from . import extension_auth as api_extension_auth  # noqa: E402, F401
from . import extension_branches as api_extension_branches  # noqa: E402, F401
from . import extension_builds as api_extension_builds  # noqa: E402, F401
from . import extension_origins as api_extension_origins  # noqa: E402, F401
from . import extension_projects as api_extension_projects  # noqa: E402, F401
from . import extension_questions as api_extension_questions  # noqa: E402, F401
from . import naming as api_naming  # noqa: E402, F401
from . import github_token as api_github_token  # noqa: E402, F401
from . import endpoint as api_endpoint  # noqa: E402, F401
from . import integrations_catalog as api_integrations_catalog  # noqa: E402, F401
from . import setup  # noqa: E402, F401  (route module: import registers its routes)
from . import host as api_host  # noqa: E402, F401
from . import host_work as api_host_work  # noqa: E402, F401
from . import server_network as api_server_network  # noqa: E402, F401
from . import readiness as api_readiness  # noqa: E402, F401
from . import box_move as api_box_move  # noqa: E402, F401
from . import this_computer as api_this_computer  # noqa: E402, F401
from . import local_host as api_local_host  # noqa: E402, F401
from . import ticket_stop as api_ticket_stop  # noqa: E402, F401
from . import chat_stop as api_chat_stop  # noqa: E402, F401
from . import agent_usage as api_agent_usage  # noqa: E402, F401
from . import agents_templates as api_agents_templates  # noqa: E402, F401
from . import agents_slack as api_agents_slack  # noqa: E402, F401
from . import endpoint_checks as api_endpoint_checks  # noqa: E402, F401
from . import workspace_keys as api_workspace_keys  # noqa: E402, F401
from . import providers as api_providers  # noqa: E402, F401
from . import team_pass as api_team_pass  # noqa: E402, F401
from . import conversations_sync as api_conversations_sync  # noqa: E402, F401
from . import conversations_workspace as api_conversations_workspace  # noqa: E402, F401
from . import my_harness as api_my_harness  # noqa: E402, F401
from . import provider_models as api_provider_models  # noqa: E402, F401
from . import change_password as api_change_password  # noqa: E402, F401
from . import invite_join as api_invite_join  # noqa: E402, F401
from . import conversations_context as api_conversations_context  # noqa: E402, F401

# isort: on

# Re-exported so `devtools.api` keeps the attribute surface its callers reach for by
# name. This is also what makes `api.<helper>` the ONE address for every shared
# helper, so a test that patches one here is patching the name every module reads.

# isort: off
from .attachments import _INLINE_IMAGE_TYPES, _SAFE_FILENAME  # noqa: E402, F401
from .attachments import _get_whisper_model, _whisper_lock, _whisper_model  # noqa: E402, F401
from .auth import _email_bypass  # noqa: E402, F401
from .chat_input import _ATTACHMENT_ERRORS, _DATA_URI_RE, _MAX_ATTACHMENTS  # noqa: E402, F401
from .chat_input import _MAX_ATTACHMENT_BYTES, _MAX_TEXT_ATTACHMENT_CHARS  # noqa: E402, F401
from .chat_input import _MAX_TOTAL_ATTACHMENT_BYTES, _artifacts_from_turn  # noqa: E402, F401
from .chat_input import (  # noqa: E402, F401
    _dialect_for,
    _fold_attachment_blocks,
    _plan_miss,
    _prepare_attachments,
    _retried_row,
)
from .chat_input import _resolve_stream_or_409  # noqa: E402, F401
from .chat_modes import PLAN_MODE_INSTRUCTIONS, _MODE_TAILS  # noqa: E402, F401
from .chat_modes import _append_mode_tail, _apply_plan_fold  # noqa: E402, F401
from .chat_modes import _assert_chat_mode, _assert_chat_model  # noqa: E402, F401
from .chat_modes import (  # noqa: E402, F401
    _resolve_chat_model,
    agent_runtimes,
    chat_default_model,
    chat_effort_runtimes,
    chat_runtimes,
)
from .chat_tools import CHAT_TOOL_DEFINITIONS, ChatTurnCeiling  # noqa: E402, F401
from .chat_tools import _GREP_EXTENSION_ARG_DESCRIPTION  # noqa: E402, F401
from .chat_tools import _GREP_PATH_ARG_DESCRIPTION, _GREP_TOOL_DESCRIPTION  # noqa: E402, F401
from .chat_tools import _RESULT_MARKERS, _TOOL_CALL_CAP  # noqa: E402, F401
from .chat_tools import _chat_turn_ceiling_s, _chunk_text, _execute_tool  # noqa: E402, F401
from .chat_tools import _round_deltas  # noqa: E402, F401
from .chat_tools import _tool_status_text  # noqa: E402, F401
from .core_chat import ANSWERS_FOLD_BLOCK, CHAT_MODES  # noqa: E402, F401
from .core_chat import QUESTIONS_FOLD_HEADER, UNANSWERED_FOLD_NOTE  # noqa: E402, F401
from .core_chat import _CHAT_SYSTEM_PROMPT_FALLBACK, _build_messages_list  # noqa: E402, F401
from .core_credentials import _credential_status_out, _credentials_valid  # noqa: E402, F401
from .core_credentials import _revalidate_credential, _run_gate_enforced  # noqa: E402, F401
from .core_credentials import _model_access_for, _on_llm_proxy  # noqa: E402, F401
from .core_credentials import _refuse_storing_subscription  # noqa: E402, F401
from .core_credentials import _refuse_subscription_on_proxy  # noqa: E402, F401
from .core_credentials import _refuse_subscription_elsewhere  # noqa: E402, F401
from .core_credentials import _set_model_access, _spends_subscription  # noqa: E402, F401
from ..credresolve import model_access_of as _model_access_of  # noqa: E402, F401
from .core_credentials import _validate_anthropic_key  # noqa: E402, F401
from .core_credentials import _validate_github_token  # noqa: E402, F401
from .core_credentials import _provider_credential_ok, scan_claimable  # noqa: E402, F401
from .core_token_run import _forget_run_verdict, _vouch_from_run  # noqa: E402, F401
from .core_harness import _clean_effort, _harness_config, _ticket_refusal  # noqa: E402, F401
from .core_harness import _harness_providers, _scan_agent_models  # noqa: E402, F401
from .core_harness import _scan_refusal  # noqa: E402, F401
from .core_projects import _email_verified, _membership_out, _project_out  # noqa: E402, F401
from .core_projects import _implicit_membership  # noqa: E402, F401
from .core_projects import ADMIN_ROLES, _workspace_admin_or_403, admin_of, manages  # noqa: E402, F401
from .core_rulebook import _rulebook_drift_cache  # noqa: E402, F401
from .core_rulebook import _rulebook_pending_stale  # noqa: E402, F401
from .core_rulebook import _rulebook_scan_status_label  # noqa: E402, F401
from .core_runner import SCAN_MAX_ATTEMPTS, SCAN_MIN_RULES  # noqa: E402, F401
from .core_runner import _maybe_enqueue_rulebook_scan, _runs_on_box  # noqa: E402, F401
from .core_streams import CrossLaneHttpError, USER_BRANCH_CAP  # noqa: E402, F401
from .core_streams import _STREAM_NEW_CHAT_DETAIL, _STREAM_READONLY_DETAIL  # noqa: E402, F401
from .core_streams import _assert_conversation_writable  # noqa: E402, F401
from .core_streams import _assert_prereqs_same_lane  # noqa: E402, F401
from .core_streams import _branch_taken, _retire_branch  # noqa: E402, F401
from .core_streams import _close_drained_sessions, _cross_lane_message  # noqa: E402, F401
from .core_streams import _cross_lane_offenders, _lane_label  # noqa: E402, F401
from .core_streams import _normalize_target_branch, _normalize_work_branch  # noqa: E402, F401
from .core_streams import _resolve_stream, _runner_caps  # noqa: E402, F401
from .core_streams import _stream_is_empty, _stream_to_out  # noqa: E402, F401
from .core_streams import MINTABLE_BRANCH_DETAIL, _varic_minted_here  # noqa: E402, F401
from .core_streams import get_stream_or_404  # noqa: E402, F401
from .core_tickets import _ARTIFACT_QUAL, _BLOCK_ARTIFACT, _BLOCK_FILE  # noqa: E402, F401
from .core_tickets import _BLOCK_HISTORY, _DESTRUCTIVE_VERB  # noqa: E402, F401
from .core_tickets import _DROP_SCHEMA_PATTERN, _GAP, _GENERIC_VERB  # noqa: E402, F401
from .core_tickets import _HISTORY_VERB, _MIGRATION_BLOCK_MSG  # noqa: E402, F401
from .core_tickets import _MIGRATION_SAFETY_CONSTRAINT  # noqa: E402, F401
from .core_tickets import _MIGRATION_VIOLATION_MSGS, _MIGRATION_WARN_MSG  # noqa: E402, F401
from .core_tickets import _WARN_BARE, _allocate_ticket_id  # noqa: E402, F401
from .core_tickets import _create_ticket_with_unique_id  # noqa: E402, F401
from .core_tickets import _latest_pr_urls, _notes_with_guardrail, _ticket_to_row  # noqa: E402, F401
from .core_tickets import lint_ticket_spec  # noqa: E402, F401
from .extract_prompts import EXTRACT_SINGLE_TICKET_PROMPT, PLAN_SOURCE_BLOCK  # noqa: E402, F401
from .extract_prompts import TICKET_EXTRACTION_LIST_PROMPT  # noqa: E402, F401
from .extract_prompts import TICKET_EXTRACTION_PROMPT  # noqa: E402, F401
from .extract_prompts import _extraction_system_prompt, _knowledge_prompt_suffix  # noqa: E402, F401
from .extract_prompts import _notes_with_spec_warnings, _prereq_candidates  # noqa: E402, F401
from .feedback import FEEDBACK_LOGS_MAX_CHARS, VALID_FEEDBACK_STATUSES  # noqa: E402, F401
from .feedback import VALID_FEEDBACK_TYPES  # noqa: E402, F401
from .harnesses import AGENT_MODEL_PERSONAS, HARNESS_PROVIDER  # noqa: E402, F401
from .harnesses import LISTED_BUILTIN_IDS, MODEL_CATALOG, RUNNABLE_RUNTIMES  # noqa: E402, F401
from .harnesses import _MODEL_IDS  # noqa: E402, F401
from .runner_jobs import _NOTE_MAX, _blocked_note  # noqa: E402, F401
from .runner_payload import RUNNER_PLAN_BLOCK, _FILE_PATH_PATTERN  # noqa: E402, F401
from .runner_payload import _claimed_app_env, _claimed_audit_body  # noqa: E402, F401
from .runner_payload import _claimed_plan_block  # noqa: E402, F401
from .runner_payload import _claimed_pr_title  # noqa: E402, F401
from .runner_payload import _claimed_stream_name, _rulebook_snapshot  # noqa: E402, F401
from .runner_payload import _select_disjoint_file_subset  # noqa: E402, F401
from .runner_payload import _ticket_target_files, _ticket_title  # noqa: E402, F401
from .runner_scan import SCAN_CLAIM_LOCK_KEY, SCAN_LEASE_MINUTES  # noqa: E402, F401
from .streams import _CHANGES_FILE_CAP, _PATCH_CHAR_CAP  # noqa: E402, F401
from .streams import _stream_compare, _stream_compare_cache  # noqa: E402, F401
from .tickets import _assert_run_allowed, _augment_notes, _path_warning  # noqa: E402, F401
from .tickets import _repo_file_set, _repo_tree_cache  # noqa: E402, F401
from .workspaces import PUBLIC_EMAIL_DOMAINS, RESERVED_SLUGS  # noqa: E402, F401
from .workspaces import SEARCH_MIN_CHARS, WORKSPACE_SLUG_RE  # noqa: E402, F401
from ..repo_branches import _repo_branch_cache  # noqa: E402, F401
# isort: on
