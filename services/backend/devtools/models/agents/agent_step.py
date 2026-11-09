from django.db import models


class AgentStep(models.Model):
    """What a turn did, in order: model text, tool calls and results, approvals, status. Written
    from the box's H4 frames, secrets already scrubbed there."""

    turn = models.ForeignKey('AgentTurn', on_delete=models.CASCADE, related_name='steps')
    seq = models.PositiveIntegerField()
    kind = models.CharField(max_length=30)
    name = models.CharField(max_length=200, blank=True, default='')
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['turn', 'seq'], name='agentstep_turn_seq')]

    def __str__(self) -> str:
        return f'{self.kind} #{self.seq} of turn {self.turn_id}'
