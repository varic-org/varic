import uuid

from django.db import models


class ChatGptLogin(models.Model):
    """One ChatGPT sign-in in progress (`devtools/agents_chatgpt.py`): the workspace's, or one
    project's override when `project` is set. A row, not a cache entry: the codex CLI runs in
    the server worker that started it, and the page asks after it from whichever worker
    answers."""

    class State(models.TextChoices):
        PENDING = 'pending'
        DONE = 'done'
        FAILED = 'failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    account = models.CharField(max_length=200, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
