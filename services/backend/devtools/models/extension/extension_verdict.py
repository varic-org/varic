from django.db import models

from core.models import TimestampedModel


class ExtensionVerdict(TimestampedModel):
    """One mark's row in a build's ledger: what became of it."""

    class Decision(models.TextChoices):
        # One row per mark, created PENDING when the build is queued; the run's reported
        # results settle each into PLACED or COULD_NOT_PLACE, and anything still pending
        # when the run ends is flipped to NO_OUTCOME. There is no quiet state.
        PENDING = 'pending', 'Queued — the run has not reported yet'
        PLACED = 'placed', 'Placed — a commit carries this mark'
        COULD_NOT_PLACE = 'could_not_place', 'Could not place'
        NO_OUTCOME = 'no_outcome', 'No outcome reported'

    build = models.ForeignKey('ExtensionBuild', on_delete=models.CASCADE, related_name='verdicts')
    # Ids INTO the packet (entries[].entry_id). Deliberately not FKs: the packet is open
    # and its interior is never normalized into tables, so these are references into a
    # document. `packet_id` is denormalized off the build.
    packet_id = models.CharField(max_length=64, blank=True, default='')
    entry_id = models.CharField(max_length=64, blank=True, default='')
    route_id = models.CharField(max_length=64, blank=True, default='')
    route_path = models.CharField(max_length=500, blank=True, default='')
    # The canonical capture mode (element|measurement|region|drawing|devtools_capture|
    # unknown), as `resolver_core.packet` canonicalised it — NOT the wire spelling.
    mode = models.CharField(max_length=32, blank=True, default='')
    decision = models.CharField(max_length=20, choices=Decision.choices)
    # Written by `extension_verdicts.record_mark_results`.
    # Why a COULD_NOT_PLACE / NO_OUTCOME mark did not become a commit, in the agent's
    # own words — printed verbatim in the PR body and on the panel poll.
    outcome_reason = models.TextField(blank=True, default='')
    # The commit the run reported for this mark.
    commit_sha = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f'{self.build_id}:{self.entry_id} {self.decision}'
