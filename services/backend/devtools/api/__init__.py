"""The devtools API router, its shared surface, and the modules the routes live in.

The 135 endpoints were split out of this file by bounded context (2026-08-21). What
stays here is what more than one context needs, plus the pieces that cannot move:

  * `router` — every split module opens with `router = api.router`, so importing it
    registers its routes. The imports at the BOTTOM of this file are that mechanism;
    they are not decorative, and their order is the route-registration order.
  * `devtools_auth`, which route decorators read at IMPORT time and so cannot be reached
    through a module attribute.
  * the handful of helpers the test suite monkeypatches as `devtools.api.<name>`
    (`_validate_anthropic_key`, `_credentials_valid`, ...). A
    by-value import elsewhere would freeze them at import time and defeat the patch,
    which is why every shared helper is reached through its defining MODULE instead.
"""

import logging
import os
import re

from django.db.models import Q
from ninja import Router
from ninja.errors import HttpError
from ninja.security import SessionAuth

from ..credresolve import anthropic_key_for
from ..models import Project
from .credential_source import (  # noqa: F401  (siblings reach it as api._anthropic_source)
    anthropic_source as _anthropic_source,
)

logger = logging.getLogger('varic.devtools')


# CSRF ON. The browser attaches the session cookie to cross-site requests, so
# without this any page on the internet could drive a signed-in user's mutations —
# including PATCH /projects/{id}/ {visibility:'team', team_id:<attacker's team>},
# which would hand their project to a workspace they've never seen. Workers and the
# extension authenticate with bearer tokens (WorkerHostAuth/ExtensionTokenAuth), not
# sessions, so they are unaffected by this.
devtools_auth = SessionAuth()


router = Router(auth=devtools_auth)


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


def _resolve_anthropic_key(project) -> str:
    """The Anthropic API key for a project-scoped LLM call: the project's OWN credential —
    its Integrations connection, or (until the columns retire) the key still in Settings, in
    the one order `credresolve` gives every path — then its workspace's. Raises a clean 400
    when there is none. Resolve this BEFORE opening a StreamingHttpResponse so the failure is a
    real HTTP status, not a mid-stream crash.

    NO DEPLOYMENT KEY, ON ANY PLANE (R577, Ashwani 2026-10-19: "My key should not be used
    from any user"). A key in this process's environment is the operator's, and it never
    pays for a project: chat, chat-stream and streams all bill here."""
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
from . import core_credentials_github as api_core_credentials_github  # noqa: E402, F401
from . import core_harness as api_core_harness  # noqa: E402, F401
from . import core_projects as api_core_projects  # noqa: E402, F401
from . import core_rulebook as api_core_rulebook  # noqa: E402, F401
from . import core_runner as api_core_runner  # noqa: E402, F401
from . import core_streams as api_core_streams  # noqa: E402, F401
from . import auth as api_auth  # noqa: E402, F401
from . import streams as api_streams  # noqa: E402, F401
from . import projects as api_projects  # noqa: E402, F401
from . import conversations as api_conversations  # noqa: E402, F401
from . import workspaces as api_workspaces  # noqa: E402, F401
from . import varic_github as api_varic_github  # noqa: E402, F401
from . import attachments as api_attachments  # noqa: E402, F401
from . import chat_stream as api_chat_stream  # noqa: E402, F401
from . import chat_projects as api_chat_projects  # noqa: E402, F401
from . import harnesses as api_harnesses  # noqa: E402, F401
from . import members as api_members  # noqa: E402, F401
from . import knowledge as api_knowledge  # noqa: E402, F401
from . import credentials as api_credentials  # noqa: E402, F401
from . import rulebook as api_rulebook  # noqa: E402, F401
from . import setup_recipe as api_setup_recipe  # noqa: E402, F401
from . import chat_messages as api_chat_messages  # noqa: E402, F401
from . import feedback as api_feedback  # noqa: E402, F401
from . import extension_assets as api_extension_assets  # noqa: E402, F401
from . import extension_auth as api_extension_auth  # noqa: E402, F401
from . import extension_branches as api_extension_branches  # noqa: E402, F401
from . import extension_builds as api_extension_builds  # noqa: E402, F401
from . import extension_origins as api_extension_origins  # noqa: E402, F401
from . import extension_projects as api_extension_projects  # noqa: E402, F401
from . import naming as api_naming  # noqa: E402, F401
from . import endpoint as api_endpoint  # noqa: E402, F401
from . import integrations_catalog as api_integrations_catalog  # noqa: E402, F401
from . import setup  # noqa: E402, F401  (route module: import registers its routes)
from . import host as api_host  # noqa: E402, F401
from . import host_work as api_host_work  # noqa: E402, F401
from . import server_network as api_server_network  # noqa: E402, F401
from . import readiness as api_readiness  # noqa: E402, F401
from . import box_move as api_box_move  # noqa: E402, F401
from . import local_host as api_local_host  # noqa: E402, F401
from . import chat_stop as api_chat_stop  # noqa: E402, F401
from . import agent_usage as api_agent_usage  # noqa: E402, F401
from . import agents_templates as api_agents_templates  # noqa: E402, F401
from . import agents_draft as api_agents_draft  # noqa: E402, F401
from . import agents_slack as api_agents_slack  # noqa: E402, F401
from . import agents_triggers as api_agents_triggers  # noqa: E402, F401
from . import endpoint_checks as api_endpoint_checks  # noqa: E402, F401
from . import workspace_keys as api_workspace_keys  # noqa: E402, F401
from . import project_repository as api_project_repository  # noqa: E402, F401
from . import providers as api_providers  # noqa: E402, F401
from . import conversations_workspace as api_conversations_workspace  # noqa: E402, F401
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
from .chat_input import _MAX_TOTAL_ATTACHMENT_BYTES  # noqa: E402, F401
from .chat_input import (  # noqa: E402, F401
    _dialect_for,
    _fold_attachment_blocks,
    _prepare_attachments,
    _retried_row,
)
from .chat_modes import _assert_chat_model  # noqa: E402, F401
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
from .core_chat import _CHAT_SYSTEM_PROMPT_FALLBACK, _build_messages_list  # noqa: E402, F401
from .core_credentials import _credential_status_out, _credentials_valid  # noqa: E402, F401
from .core_credentials import _revalidate_credential  # noqa: E402, F401
from .core_credentials import _model_access_for, _on_llm_proxy  # noqa: E402, F401
from .core_credentials import _refuse_storing_subscription  # noqa: E402, F401
from .core_credentials import _refuse_subscription_on_proxy  # noqa: E402, F401
from .core_credentials import _refuse_subscription_elsewhere  # noqa: E402, F401
from .core_credentials import _set_model_access, _spends_subscription  # noqa: E402, F401
from ..credresolve import model_access_of as _model_access_of  # noqa: E402, F401
from .core_credentials import _validate_anthropic_key  # noqa: E402, F401
from .core_credentials import _provider_credential_ok, scan_claimable  # noqa: E402, F401
from .core_token_run import _forget_run_verdict, _vouch_from_run  # noqa: E402, F401
from .core_harness import _clean_effort, _harness_config  # noqa: E402, F401
from .core_harness import _harness_providers, _scan_agent_models  # noqa: E402, F401
from .core_harness import _scan_refusal  # noqa: E402, F401
from .core_projects import _email_verified, _membership_out, _project_out  # noqa: E402, F401
from .core_projects import _implicit_membership, active_workspace, open_workspace  # noqa: E402, F401
from .core_projects import ADMIN_ROLES, _workspace_admin_or_403, admin_of, manages  # noqa: E402, F401
from .core_rulebook import _rulebook_drift_cache  # noqa: E402, F401
from .core_rulebook import _rulebook_pending_stale  # noqa: E402, F401
from .core_rulebook import _rulebook_scan_status_label  # noqa: E402, F401
from .core_runner import _maybe_enqueue_rulebook_scan, _runs_on_box  # noqa: E402, F401
from .core_streams import _branch_taken, _retire_branch  # noqa: E402, F401
from .core_streams import _normalize_target_branch, _normalize_work_branch  # noqa: E402, F401
from .core_streams import _stream_to_out  # noqa: E402, F401
from .core_streams import MINTABLE_BRANCH_DETAIL, _varic_minted_here  # noqa: E402, F401
from .core_streams import get_stream_or_404  # noqa: E402, F401
from .feedback import FEEDBACK_LOGS_MAX_CHARS, VALID_FEEDBACK_STATUSES  # noqa: E402, F401
from .feedback import VALID_FEEDBACK_TYPES  # noqa: E402, F401
from .harnesses import AGENT_MODEL_PERSONAS, HARNESS_PROVIDER  # noqa: E402, F401
from .harnesses import LISTED_BUILTIN_IDS, MODEL_CATALOG, RUNNABLE_RUNTIMES  # noqa: E402, F401
from .harnesses import _MODEL_IDS  # noqa: E402, F401
from .workspaces import PUBLIC_EMAIL_DOMAINS, RESERVED_SLUGS  # noqa: E402, F401
from .workspaces import SEARCH_MIN_CHARS, WORKSPACE_SLUG_RE  # noqa: E402, F401
from ..repo_branches import _repo_branch_cache  # noqa: E402, F401
# isort: on
