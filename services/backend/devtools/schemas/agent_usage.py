from datetime import datetime

from ninja import Schema


class UsageTotals(Schema):
    runs: int
    failed: int
    cost_usd: float
    unpriced_runs: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


class UsagePerRun(Schema):
    cost_usd: float | None
    tokens: float | None
    duration_ms: float | None


class UsageDay(Schema):
    date: str
    runs: int
    failed: int
    cost_usd: float
    tokens: int


class UsageByModel(Schema):
    model: str
    runs: int
    cost_usd: float | None
    tokens: int


class UsageBySource(Schema):
    source: str
    runs: int
    cost_usd: float | None
    tokens: int


class UsageRecent(Schema):
    turn_id: int | None
    session: int
    source: str
    status: str
    model: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost_usd: float | None
    priced_by: str
    duration_ms: int | None
    ended_at: datetime
    chat_exists: bool
    outcome: str
    started_by: str


class AgentUsageReport(Schema):
    days: int
    tz: str
    totals: UsageTotals
    per_run: UsagePerRun
    daily: list[UsageDay]
    by_model: list[UsageByModel]
    by_source: list[UsageBySource]
    recent: list[UsageRecent]
