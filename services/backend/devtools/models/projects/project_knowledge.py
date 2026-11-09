from django.db import models

from core.models import TimestampedModel


class ProjectKnowledge(TimestampedModel):
    """Per-project product-intent entry — the maintainer-authored knowledge base (§2.4 of
    docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md, D5/D6/D13).

    What only the maintainer knows: what the product is, who the users are, scale, business
    constraints, deliberate non-goals. If it is derivable from the repo it belongs in
    ProjectRulebook; if it is "how to boot the app" it belongs in the run recipe. Entries
    assert intent, never mechanics.

    Prompt-only, like ProjectLesson — an entry is NEVER written to a customer worktree.
    Blessed entries are ALWAYS injected (D7: no retrieval layer in v1) at three surfaces:
    chat→ticket extraction, the preview build brief, and the runner worker prompt. The
    caps that keep that safe live in knowledge.py, not in prose."""

    class Status(models.TextChoices):
        BLESSED = 'blessed', 'Blessed'  # v1: maintainer-created ⇒ blessed at create
        PROPOSED = 'proposed', 'Proposed'  # reserved for v2 system-drafting
        RETIRED = 'retired', 'Retired'

    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='knowledge')
    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='+')
    text = models.CharField(max_length=300)  # one entry = one sentence-ish
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.BLESSED)
    # NO `provenance` COLUMN. It held one value on every row ever written and NOTHING read it
    # back — not a filter, not a branch, not a rendered line. `status` already carries the only
    # distinction that acts: `blessed` injects, the others do not. If v2 system-drafting ever
    # lands it can add the column then, with a reader, instead of carrying an empty one now.
    position = models.PositiveIntegerField(default=0)  # the author's ordering

    class Meta:
        ordering = ['position', 'id']
        verbose_name_plural = 'project knowledge'

    def __str__(self):
        return f'Knowledge(project={self.project_id}, {self.status}: {self.text[:40]})'
