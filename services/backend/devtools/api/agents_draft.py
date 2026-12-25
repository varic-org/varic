from ninja.errors import HttpError

from .. import agents_draft, agents_take_back
from ..schemas import AgentDraftNeeds, AgentDraftTurn, AgentTakeBack
from . import get_project_or_404
from .agents import _agent, router

NOT_HERE = 'The requested agent does not exist.'


def _where(request, data):
    """The agent being set up and the project it would run on, or None."""
    agent = _agent(request, data.agent_id)
    if data.workspace_id not in (None, agent.workspace_id):
        raise HttpError(404, NOT_HERE)
    if data.project_id is None:
        return agent, None
    project = get_project_or_404(request, data.project_id)
    if project.workspace_id != agent.workspace_id:
        raise HttpError(404, NOT_HERE)
    return agent, project


@router.post('/draft/turn/')
def draft_turn(request, data: AgentDraftTurn):
    """Create via AI: the assistant's next message about the agent being set up, on the project
    it would run on (`project_id`) or on none. Nothing is saved."""
    agent, project = _where(request, data)
    messages = [m.dict() for m in data.messages]
    return agents_draft.turn(
        agent, project, data.model.strip(), messages, data.form, actor=request.user
    )


@router.post('/draft/needs/')
def draft_needs(request, data: AgentDraftNeeds):
    """Which of a reply's needs are still missing. Asks no model."""
    agent, project = _where(request, data)
    needs = [n.dict() for n in data.needs]
    return agents_draft.recheck(
        agent, project, data.model.strip(), data.form, needs, actor=request.user
    )


@router.post('/{int:agent_id}/take-back/')
def take_back(request, agent_id: int, data: AgentTakeBack):
    """Delete a new agent its setup was left without work on -> {deleted}. False: it has work, or
    is not `as_made` any more, and stays."""
    return {'deleted': agents_take_back.take_back(_agent(request, agent_id), data.as_made)}
