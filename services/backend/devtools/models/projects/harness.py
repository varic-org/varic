from django.db import models

from core.models import TimestampedModel


class DevToolsHarness(TimestampedModel):
    """A named model-configuration bundle driving runner model selection. Built-ins
    (fast/balanced/quality) are owned by no one and read-only; customs belong to a
    user. Replaces the fixed intelligence_level tiers (kept as deprecated fallback)."""

    # Slug for builtins ('claude'/'codex'/'gemini'), uuid4 hex for customs.
    id = models.CharField(max_length=64, primary_key=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True)
    # null = built-in; user-owned rows cascade with the user.
    owner = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.CASCADE, related_name='owned_harnesses'
    )
    is_builtin = models.BooleanField(default=False)
    worker_model = models.CharField(max_length=100)
    review_model = models.CharField(max_length=100)
    # Per-slot reasoning effort (FB-19). NULL = unset — the model runs on its own
    # default. Values come from the catalog row's reasoning_levels (codex:
    # low/medium/high/xhigh); a model with no levels stores NULL, never a value.
    worker_effort = models.CharField(max_length=16, null=True, blank=True)
    review_effort = models.CharField(max_length=16, null=True, blank=True)
    premap_enabled = models.BooleanField(default=False)
    arch_review_enabled = models.BooleanField(default=False)
    # Per-persona review-model overrides: {sherlock|bughunter|architect: model-id}.
    # An absent key means "inherit review_model".
    agent_models = models.JSONField(default=dict)

    class Meta:
        ordering = ['created_at']
        verbose_name_plural = 'harnesses'

    def __str__(self):
        return self.name
