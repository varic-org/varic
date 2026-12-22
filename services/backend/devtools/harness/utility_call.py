"""One of Varic's own short calls at the mid tier, as a response a test can read."""

from ninja.errors import HttpError

from .. import utility_llm


class Answer:
    def __init__(self, status_code, text='', detail=''):
        self.status_code, self.text, self.content, self.detail = status_code, text, text, detail

    def json(self):
        return {'detail': self.detail}


def ask(project, model='', max_tokens=4096) -> Answer:
    """200 with the model's `text`, or the refusal's status with its `detail`."""
    # Read again, as a route would: the caller's object may hold a credential row it changed.
    project = type(project).objects.get(pk=project.pk)
    try:
        chosen = utility_llm.model_at(project, 'mid', model)
        ask_ = utility_llm.asker(project, chosen, 'extract')
        return Answer(200, ask_('Extract.', 'add alerts', max_tokens).text)
    except HttpError as exc:
        return Answer(exc.status_code, detail=str(exc.message))
