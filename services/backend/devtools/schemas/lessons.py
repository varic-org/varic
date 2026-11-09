"""ReasoningBank: the runner-facing lesson recall/capture shapes and the
owner-facing per-project stats.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


# ── ReasoningBank (per-project learned lessons) — runner-facing shapes ──────────
class RunnerLessonOut(Schema):
    kind: str
    title: str
    body: str
    agent: str
    tags: list[str]


class RunnerLessonsOut(Schema):
    rendered: str = ''  # compact markdown for prompt injection ('' when none)
    ids: list[int] = []  # recalled lesson ids (for complete_job provenance)
    lessons: list[RunnerLessonOut] = []


class RunnerLessonIn(Schema):
    agent: str = ''
    kind: str = 'avoid'
    title: str
    body: str = ''
    tags: list[str] = []
    path_globs: list[str] = []
    outcome: str = 'failure'
    source_run_id: int | None = None
    source_job_id: str | None = None


class RunnerLessonsCaptureIn(Schema):
    """Capture batch wrapper. `recalled_lesson_ids` are the lessons surfaced to THIS
    ticket's run — the runner must send them because capture runs in the per-ticket
    finally BEFORE complete_job persists RunJob.recalled_lesson_ids, so the backend
    cannot read them off the job at capture time. They drive conditional reinforcement
    (recalled-but-recurred → decay) in upsert_lesson. `clean` (cap_status=='done' and
    no findings, runner-computed) gates the grounded positive signal: when True the
    recalled lessons are credited as having HELPED. Defaults False → back-compat with
    older runners (no clean flag = no helped credit)."""

    recalled_lesson_ids: list[int] = []
    lessons: list[RunnerLessonIn] = []
    clean: bool = False


class ReasoningBankModeIn(Schema):
    mode: str


class ReasoningBankTopLessonOut(Schema):
    title: str
    kind: str
    agent: str
    confidence: float
    hit_count: int
    helped_count: int
    miss_count: int


class ReasoningBankStatsOut(Schema):
    mode: str
    active: int
    retired: int
    total: int
    avg_confidence: float
    hit_total: int
    helped_total: int
    miss_total: int
    usefulness: float
    recurred_rate: float
    created_last_7d: int
    created_last_30d: int
    by_kind: dict[str, int]
    top_lessons: list[ReasoningBankTopLessonOut]
