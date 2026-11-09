from django.db import models

from core.models import TimestampedModel


class ExtensionVerdict(TimestampedModel):
    """One resolver decision about one mark — TYPED, not prose (memo §3.4, plan §8.5).

    "If scoring is ever wanted, it gets built from real data rather than invented
    weights." That only holds if the verdict is queryable. A free-form paragraph in the
    PR body is a good audit surface for a human and a useless training set: you cannot
    ask it "what is M2 for class C marks where the framework hint was absent" without
    parsing English, and by the time anyone wants that number the corpus is already
    written. Hence columns, decided before the resolver exists.

    One row per RESOLVED MARK, written by `extension_verdicts.record`. It is a straight
    projection of `resolver_core.ResolutionVerdict`, which is where the shape is decided;
    the columns here exist so the corpus is QUERYABLE without parsing JSON per row. The
    columns that are JSON (`candidates`, `signals`, `evidence_reasons`) are the ones with
    no fixed arity — a list of considered locations is not a column.

    THE THREE OUTCOME COLUMNS ARE TRI-STATE (`human_agreed`, `pr_merged`, and by extension
    `question_asked`'s companion `refused`): None means "not known yet", which is what
    every fresh verdict is. A bool default would make "nobody has looked" indistinguishable
    from "the human said no", and that distinction is the entire value of the corpus.
    """

    class EvidenceClass(models.TextChoices):
        # OQ-1: bands are by EVIDENCE class, which is objective. The model's self-report
        # may only ever DOWNGRADE a verdict, never promote one.
        EXACT = 'A', 'A — exact (readable rule, data-testid or sourcemap hit)'
        STRONG = 'B', 'B — strong (unique text match / single unambiguous element)'
        WEAK = 'C', 'C — weak (region ink, or text matching in several places)'

    class Decision(models.TextChoices):
        # ── The ledger states (2026-08-27, EVIDENCE_THROUGH_PLAN §4) ────────────────
        # One row per mark, created at QUEUE time as PENDING; the runner's completion
        # payload settles each into PLACED or COULD_NOT_PLACE, and anything still
        # pending when the run reports is flipped to NO_OUTCOME — a bug surfaced,
        # never a mark swallowed. There is no quiet state.
        PENDING = 'pending', 'Queued — the coding run has not reported yet'
        PLACED = 'placed', 'Placed — a commit carries this mark'
        COULD_NOT_PLACE = 'could_not_place', 'Could not place'
        NO_OUTCOME = 'no_outcome', 'No outcome reported'
        # ── Historical states (the resolver era). KEPT so old rows stay valid; no new
        # row is ever written with these.
        APPLIED = 'applied', 'Applied'
        APPLIED_FLAGGED = 'applied_flagged', 'Applied with a check-me note'
        ASKED = 'asked', 'Asked the designer'
        SKIPPED = 'skipped', 'Skipped'

    build = models.ForeignKey('ExtensionBuild', on_delete=models.CASCADE, related_name='verdicts')
    # Ids INTO the packet (entries[].entry_id, targets{} key). Deliberately not FKs:
    # the packet is open and its interior is never normalized into tables, so these are
    # references into a document, exactly like the packet's own internal references.
    # The packet this mark came from. Denormalized off the build so the corpus can be
    # grouped by packet without a join, which is how M2 is measured.
    packet_id = models.CharField(max_length=64, blank=True, default='')
    entry_id = models.CharField(max_length=64, blank=True, default='')
    target_id = models.CharField(max_length=64, blank=True, default='')
    route_id = models.CharField(max_length=64, blank=True, default='')
    route_path = models.CharField(max_length=500, blank=True, default='')
    # The canonical capture mode (element|measurement|region|drawing|devtools_capture|
    # unknown), as resolver_core canonicalised it — NOT the wire spelling.
    mode = models.CharField(max_length=32, blank=True, default='')
    evidence_class = models.CharField(max_length=1, choices=EvidenceClass.choices)
    decision = models.CharField(max_length=20, choices=Decision.choices)
    file_path = models.CharField(max_length=500, blank=True, default='')
    line = models.IntegerField(null=True, blank=True)
    # definition | call_site | unknown. Load-bearing (plan §8.1): editing a shared
    # Button.tsx when the designer meant one usage on /pricing changes forty screens, and
    # `unknown` costs the verdict its silent-apply band rather than being a placeholder.
    location_kind = models.CharField(max_length=20, blank=True, default='')
    # The model's own number. Stored SEPARATELY from evidence_class precisely so the two
    # can be compared later — that comparison is the calibration measurement.
    model_confidence = models.FloatField(null=True, blank=True)
    # The model's RAW self-report ('A', 'very confident', ''), kept un-normalized: when a
    # band turns out wrong, what the model actually said is the interesting datum.
    model_class_report = models.CharField(max_length=64, blank=True, default='')
    model_downgraded = models.BooleanField(default=False)
    # THE FULL CANDIDATE SET, including the ones walked back from:
    # [{path, line, kind, symbol, score, why, step, chosen}]. The rejected candidates are
    # the point — a resolver that logs only its answer cannot be told apart from one that
    # guessed first and never looked (memo §5.2, and it is what lets a reviewer catch a
    # wrong edit in seconds). Replaces the never-written `rejected_alternatives`: two
    # overlapping columns for one fact is how a corpus becomes unqueryable.
    candidates = models.JSONField(default=list)
    # What `evidence.classify` computed the band FROM — the objective repo facts and the
    # sentences it produced. Both go in the PR body verbatim, so the audit surface and the
    # training row cannot disagree.
    signals = models.JSONField(default=dict)
    evidence_reasons = models.JSONField(default=list)
    # apply_silently | apply_with_note | ask — the BEHAVIOUR the band selected (plan §8.2).
    # Stored rather than re-derived, because the mapping may change and a verdict must
    # still say what was actually done at the time.
    band_action = models.CharField(max_length=20, blank=True, default='')
    # The ticket whose ONE commit carries this change (plan §8.3: one commit per change,
    # so a bad one can be dropped without unpicking the rest). Blank when the mark was
    # asked about or skipped. Deliberately not an FK: a ticket deleted by a human must not
    # take the verdict — and therefore the M1 merge-rate measurement — with it.
    ticket_id = models.CharField(max_length=20, blank=True, default='')
    question_asked = models.BooleanField(default=False)
    refused = models.BooleanField(default=False)
    refusal_reason = models.TextField(blank=True, default='')
    steps = models.IntegerField(default=0)
    tool_calls = models.JSONField(default=list)
    # How many screenshots the agent was SHOWN for this mark. An input fact, not an
    # evidence signal — deliberately its own column rather than a key in `signals`, which
    # feeds the band and which a picture must never move. It is here because §8.5's promise
    # is that scoring gets built from real data, and "did seeing the page help?" is
    # unanswerable from a corpus where every row looks the same either way.
    saw_images = models.SmallIntegerField(default=0)
    # Filled in LATER, never by the resolver: the human's answer to the question this
    # verdict asked, and what became of the PR. Null = nobody has looked yet.
    human_agreed = models.BooleanField(null=True, blank=True)
    pr_merged = models.BooleanField(null=True, blank=True)
    note = models.TextField(blank=True, default='')
    # ── Ledger outcome columns (EVIDENCE_THROUGH_PLAN §4). Written by
    # `extension_verdicts.record_mark_results`, never by anything that judges. ──────
    # Why a COULD_NOT_PLACE / NO_OUTCOME mark did not become a commit, in the coding
    # agent's own words — printed verbatim in the PR body and on the panel poll.
    outcome_reason = models.TextField(blank=True, default='')
    # The commit whose trailer (`Varic-Mark: <key>`) claimed this mark. The trailer,
    # never the commit ordinal, is the attribution key — ordinals shift the moment one
    # mark cannot be placed.
    commit_sha = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f'{self.build_id}:{self.entry_id} {self.evidence_class}/{self.decision}'
