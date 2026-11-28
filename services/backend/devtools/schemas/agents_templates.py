from ninja import Schema


class AgentFromTemplate(Schema):
    project_id: int | None = None
    workspace_id: int | None = None
    key: str
    inputs: dict = {}
    name: str | None = None
    tz: str | None = None
    provider: str = ''
    model: str = ''
    effort: str = ''
    repos: list[str] = []
