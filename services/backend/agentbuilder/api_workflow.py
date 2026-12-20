"""Workflow platform API (Level 1 — WS-C).

Implements the frozen S4 schemas (schemas.py): the workflow-palette registry, the
WorkflowDefinition CRUD the canvas saves to, the run records, run trigger, and the
gate decision. Mounted alongside the legacy agent API under /api/agent/workflow*.

Ownership: every definition/run is scoped to request.user via its project. The
trigger + gate-approve endpoints pull the project's own encrypted GitHub token to
read/act — the graph never holds creds (the Seam-1 secret-free invariant).

This is the wire-up only; the engine, nodes, and graphs it calls are the other
Level-1 workstreams. Builds against a stub when those aren't present (here they
are), exactly as the architect plan specified.
"""

from ninja import Router
from ninja.security import SessionAuth

from .github_identity import (  # noqa: F401  (re-exported: run_builder, devtools.api, tests)
    IDENTITY_BOT,
    _github_error_reason,
    _github_token,
    _github_token_and_identity,
)

router = Router(auth=SessionAuth())  # CSRF on — see devtools/api/__init__.py devtools_auth

# --- the route modules -------------------------------------------------------
# The 27 endpoints were split out of this file by bounded context (2026-08-22). What
# stays here is what cannot move: `router` itself, which every route module opens with
# `router = aw.router`, and the `github_identity` re-export three other modules and two
# suites reach as `api_workflow.<name>`.
#
# THESE IMPORTS ARE THE REGISTRATION MECHANISM, not decoration: importing a route module
# runs its decorators, and this order is the route-registration order. A handler in a
# module nobody imports is a 404 that no unit test can see — `infra/scripts/check_api_parity.py`
# is the gate that would, and it globs `api_workflow*.py` for exactly that reason.

# isort: off
from . import api_workflow_catalog  # noqa: E402, F401
from . import api_workflow_connections  # noqa: E402, F401
from . import api_workflow_github  # noqa: E402, F401
from . import api_workflow_slack  # noqa: E402, F401
from . import api_workflow_slack_oauth  # noqa: E402, F401
from . import api_workflow_definitions  # noqa: E402, F401
from . import api_workflow_runs  # noqa: E402, F401
from . import api_workflow_trigger  # noqa: E402, F401
from . import api_workflow_github_oauth  # noqa: E402, F401
from . import api_workflow_github_oauth_callback  # noqa: E402, F401
from . import api_workflow_github_oauth_finish  # noqa: E402, F401
from . import api_workflow_github_repos  # noqa: E402, F401
from . import api_workflow_mcp_oauth  # noqa: E402, F401
from . import api_workflow_mcp_oauth_callback  # noqa: E402, F401
from . import api_workflow_reach  # noqa: E402, F401

# isort: on

# Re-exported so `agentbuilder.api_workflow` keeps the attribute surface its callers
# reach for by name. This is also what makes `aw.<helper>` the ONE address for every
# shared helper, so a test that patches one here is patching the name every route
# module reads.

# isort: off
from .api_workflow_connections import _acting_ids, _conn_row  # noqa: E402, F401
from .api_workflow_connections import _owned_connection  # noqa: E402, F401
from .api_workflow_definitions import _validate_agent_models  # noqa: E402, F401
from .api_workflow_catalog import _member_skills, _owned_skill, _skill_row  # noqa: E402, F401
from .api_workflow_catalog import _skill_workspace  # noqa: E402, F401
from .api_workflow_github import _PR_ACTION_TRIGGER, _projects_for_repo  # noqa: E402, F401
from .api_workflow_github import _trigger_key, _verify_github_sig  # noqa: E402, F401
from .api_workflow_rows import _def_row, _failure_reason, _get_owned_project  # noqa: E402, F401
from .api_workflow_rows import _get_project, _last_run_summary, _node_run_row  # noqa: E402, F401
from .api_workflow_rows import _node_tallies, _owned_def, _owned_run  # noqa: E402, F401
from .api_workflow_rows import _owner_run, _project_access_q, _reviewer  # noqa: E402, F401
from .api_workflow_rows import _run_row  # noqa: E402, F401
from .api_workflow_schemas import ConnectionIn, ConnectionRow  # noqa: E402, F401
from .api_workflow_schemas import GateDecision, GenerateQueryIn  # noqa: E402, F401
from .api_workflow_schemas import GenerateQueryOut, RunDefinitionIn  # noqa: E402, F401
from .api_workflow_schemas import GitHubDisconnectOut, GitHubLinkIn  # noqa: E402, F401
from .api_workflow_schemas import GitHubLinkOut  # noqa: E402, F401
from .api_workflow_schemas import GitHubRepoRow, GitHubReposOut  # noqa: E402, F401
from .api_workflow_schemas import SkillIn, SkillRow, TemplateRow  # noqa: E402, F401
from .api_workflow_slack import _slack_dedup_clear, _slack_dedup_seen  # noqa: E402, F401

# isort: on
