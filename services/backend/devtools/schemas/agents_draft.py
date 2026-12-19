from typing import Literal

from ninja import Field, Schema


class AgentTakeBack(Schema):
    #: The agent as the server returned it when it was made.
    as_made: dict


class DraftMessage(Schema):
    role: Literal['user', 'assistant']
    #: Over any reply (agents_draft.MOST_REPLY), which the client sends back as it was.
    text: str = Field(max_length=70_000)


class _AgentDraft(Schema):
    project_id: int | None = None
    workspace_id: int | None = None
    agent_id: int
    model: str = ''
    form: dict = {}


class AgentDraftTurn(_AgentDraft):
    messages: list[DraftMessage] = Field(min_length=1, max_length=40)


class DraftNeed(Schema):
    kind: str
    label: str = ''
    why: str = ''


class AgentDraftNeeds(_AgentDraft):
    needs: list[DraftNeed] = Field(max_length=20)
