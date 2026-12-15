"""Model package for the devtools app.

One model per module, grouped by domain. This __init__ re-exports every name the
old single-file `devtools/models.py` exposed, so `from ..models import X` keeps
working unchanged at all 79 call sites — the split is invisible to the rest of the
codebase and to Django (migrations reference app_label.ModelName, not the module).
"""

from .accounts import (
    EmailVerification,
    GitHubAccount,
    Workspace,
    WorkspaceCredential,
    WorkspaceDomain,
    WorkspaceInvite,
    WorkspaceMembership,
    WorkspaceModelUse,
)
from .agents import (
    Agent,
    AgentEvent,
    AgentStep,
    AgentTrigger,
    AgentTurn,
    AgentUsage,
    ChatGptLogin,
)
from .conversations import DevToolsAttachment, DevToolsConversation, DevToolsMessage
from .extension import (
    ExtensionAsset,
    ExtensionBuild,
    ExtensionQuestion,
    ExtensionToken,
    ExtensionVerdict,
)
from .feedback import Feedback
from .issues import IssueFingerprint, IssueLink, PullRequestComment
from .projects import (
    DevToolsHarness,
    EndpointCheckRun,
    Project,
    ProjectCredential,
    ProjectKnowledge,
    ProjectLesson,
    ProjectRulebook,
    ProjectSettingChange,
    ProjectSetupRecipe,
    ProjectSiteOrigin,
)
from .runs import (
    BoxInstallToken,
    HostWork,
    JobLlmToken,
    LlmProxyUsage,
    RetiredBranch,
    Run,
    RunJob,
    RunnerToken,
    RunSession,
    WorkerHost,
    WorkerHostProject,
)
from .runs.runner_token import generate_runner_token
from .runs.worker_host import generate_worker_host_token
from .tickets import DevToolsExtractedTicket, DevToolsPlan, DevToolsTicket

__all__ = [
    'Agent',
    'AgentEvent',
    'AgentStep',
    'AgentTrigger',
    'ChatGptLogin',
    'AgentTurn',
    'AgentUsage',
    'DevToolsAttachment',
    'DevToolsConversation',
    'DevToolsExtractedTicket',
    'DevToolsHarness',
    'EndpointCheckRun',
    'DevToolsMessage',
    'DevToolsPlan',
    'DevToolsTicket',
    'EmailVerification',
    'ExtensionAsset',
    'ExtensionBuild',
    'ExtensionQuestion',
    'ExtensionToken',
    'ExtensionVerdict',
    'Feedback',
    'GitHubAccount',
    'IssueFingerprint',
    'IssueLink',
    'PullRequestComment',
    'Project',
    'ProjectCredential',
    'ProjectKnowledge',
    'ProjectLesson',
    'ProjectRulebook',
    'ProjectSetupRecipe',
    'ProjectSettingChange',
    'ProjectSiteOrigin',
    'RetiredBranch',
    'Run',
    'RunJob',
    'RunSession',
    'HostWork',
    'BoxInstallToken',
    'JobLlmToken',
    'LlmProxyUsage',
    'RunnerToken',
    'WorkerHost',
    'WorkerHostProject',
    'Workspace',
    'WorkspaceCredential',
    'WorkspaceDomain',
    'WorkspaceInvite',
    'WorkspaceMembership',
    'WorkspaceModelUse',
    'generate_runner_token',
    'generate_worker_host_token',
]
