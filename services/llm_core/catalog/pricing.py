# Vendored from backend/devtools/pricing.py (M6 R2). Pure Decimal; no Django.
# The desktop bundles orchestrator/ + runner/ (NOT backend/), so this is copied
# in to keep the local chat self-contained. Keep in sync with the backend copy.
import logging
from datetime import date, datetime, timezone
from decimal import Decimal

from .model_catalog_gen import NAMESPACES, provider_for

logger = logging.getLogger(__name__)

MODEL_PRICING: dict[str, tuple[Decimal, Decimal]] = {
    # Fable 5 is selectable in the cloud (`_resolve_agent_model` passes any claude id
    # through) and was absent here, so every step on it priced None and made the run's
    # total None. $10/$50 per MTok, cache reads at 0.1x.
    'claude-fable-5-2': (Decimal('8.00'), Decimal('40.00')),
    'claude-opus-5-6': (Decimal('4.00'), Decimal('20.00')),
    'claude-opus-5-5': (Decimal('4.00'), Decimal('20.00')),
    'claude-sonnet-5-6': (Decimal('2.00'), Decimal('10.00')),
    'claude-sonnet-5-5': (Decimal('2.00'), Decimal('10.00')),
    # Haiku 5.5: $0.10/$0.50 up to 100K prompt tokens ($0.50/$2.50 beyond); the base rate.
    'claude-haiku-5-5': (Decimal('0.10'), Decimal('0.50')),
    'claude-fable-5': (Decimal('10.00'), Decimal('50.00')),
    'claude-opus-4-8': (Decimal('5.00'), Decimal('25.00')),
    'claude-opus-4-7': (Decimal('5.00'), Decimal('25.00')),
    'claude-opus-4-6': (Decimal('5.00'), Decimal('25.00')),
    'claude-sonnet-4-6': (Decimal('3.00'), Decimal('15.00')),
    'claude-haiku-4-5': (Decimal('1.00'), Decimal('5.00')),
    'claude-haiku-4-5-20251001': (Decimal('1.00'), Decimal('5.00')),
    # OpenAI rows (codex dialect) — $/MTok from services/model_catalog.json's
    # pricing blocks. Without them every codex call logs "Unknown model for
    # pricing" and reports no cost at all.
    'gpt-6.3-astra': (Decimal('8.00'), Decimal('40.00')),
    'gpt-6.2-sol': (Decimal('2.00'), Decimal('10.00')),
    'gpt-6.1-terra': (Decimal('1.00'), Decimal('5.00')),
    'gpt-6-luna': (Decimal('0.10'), Decimal('0.50')),
    'gpt-5.6-sol': (Decimal('5.00'), Decimal('30.00')),
    'gpt-5.6-terra': (Decimal('2.50'), Decimal('15.00')),
    'gpt-5.6-luna': (Decimal('1.00'), Decimal('6.00')),
    # Gemini rows (pi dialect and the HTTP loop) — Google's paid-tier list price
    # (ai.google.dev/gemini-api/docs/pricing, 2026-10-19; Pro at <=200k prompt tokens).
    # Gemini 4 + 3.8 Flash: aistudio.google.com/docs/pricing. 3.6 and 3.8 Flash are at their
    # price through 2026-12-31; PRICE_CHANGES holds the next one.
    'gemini-4-carbon': (Decimal('4.00'), Decimal('20.00')),
    'gemini-4-neon': (Decimal('3.00'), Decimal('15.00')),
    'gemini-4-hydrogen': (Decimal('1.50'), Decimal('7.50')),
    'gemini-helium': (Decimal('1.50'), Decimal('7.50')),
    'gemini-3.8-flash': (Decimal('0.75'), Decimal('3.75')),
    'gemini-3.1-pro-preview': (Decimal('2.00'), Decimal('12.00')),
    'gemini-3.6-flash': (Decimal('0.75'), Decimal('3.75')),
    'gemini-3.5-flash-lite': (Decimal('0.30'), Decimal('2.50')),
    # Legacy IDs (may appear in historical conversation.model rows)
    'claude-opus-4-5': (Decimal('5.00'), Decimal('25.00')),
    'claude-sonnet-4-5': (Decimal('3.00'), Decimal('15.00')),
    # Retired Feb 19 2026; kept for historical records
    'claude-haiku-3-5': (Decimal('0.80'), Decimal('4.00')),
}


# $/MTok cache-READ rates, for models whose vendor reports cached input tokens
# (codex's `cached_input_tokens`). Values copied from services/model_catalog.json
# pricing blocks — NOT invented. A model absent here bills its cached tokens at
# the FULL input rate: conservative over-billing is honest when the cache rate
# is unknown; a fabricated discount is not.
MODEL_CACHE_READ_PRICING: dict[str, Decimal] = {
    'gpt-6.3-astra': Decimal('0.40'),
    'gpt-6.2-sol': Decimal('0.10'),
    'gpt-6.1-terra': Decimal('0.05'),
    'gpt-6-luna': Decimal('0.01'),
    'gpt-5.6-sol': Decimal('0.50'),
    'gpt-5.6-terra': Decimal('0.25'),
    'gpt-5.6-luna': Decimal('0.10'),
    'gemini-4-carbon': Decimal('0.20'),
    'gemini-4-neon': Decimal('0.15'),
    'gemini-4-hydrogen': Decimal('0.075'),
    'gemini-helium': Decimal('0.075'),
    'gemini-3.8-flash': Decimal('0.075'),
    'gemini-3.1-pro-preview': Decimal('0.20'),
    'gemini-3.6-flash': Decimal('0.075'),
    'gemini-3.5-flash-lite': Decimal('0.03'),
    # Anthropic bills a cache READ at 0.1x the input rate (Claude API reference, prompt
    # caching). These rows arrived with the cloud workflow steps (agentbuilder.metrics),
    # which call the API directly and price the read themselves; before them a cached
    # Claude prompt was billed here at the full input rate, 10x over.
    'claude-fable-5-2': Decimal('0.20'),
    'claude-opus-5-6': Decimal('0.20'),
    'claude-opus-5-5': Decimal('0.20'),
    'claude-sonnet-5-6': Decimal('0.10'),
    'claude-sonnet-5-5': Decimal('0.10'),
    'claude-haiku-5-5': Decimal('0.01'),
    'claude-fable-5': Decimal('1.00'),
    'claude-opus-4-8': Decimal('0.50'),
    'claude-opus-4-7': Decimal('0.50'),
    'claude-opus-4-6': Decimal('0.50'),
    'claude-sonnet-4-6': Decimal('0.30'),
    'claude-haiku-4-5': Decimal('0.10'),
    'claude-haiku-4-5-20251001': Decimal('0.10'),
}


# $/MTok cache-WRITE rates: Anthropic bills the 5-minute entry at 1.25x the input rate
# (the 1h entry at 2x — not used anywhere in this repo). Until these rows existed a write
# was priced as plain input, and the caching PR's one live run read $0.015314 on the
# panel against $0.017632 on the invoice. OpenAI bills no write premium (its catalog rows
# carry `cache_write: 0.0`), so there is no row here: a model absent bills the write at
# the full input rate — the same conservative rule as the read table.
MODEL_CACHE_WRITE_PRICING: dict[str, Decimal] = {
    model: MODEL_PRICING[model][0] * Decimal('1.25')
    for model in MODEL_CACHE_READ_PRICING
    if model.startswith('claude-')
}


# A price the vendor announced for a later day: model -> (first day, input, output, cache read).
PRICE_CHANGES: dict[str, tuple[date, Decimal, Decimal, Decimal]] = {
    'gemini-3.8-flash': (date(2027, 1, 1), Decimal('1.50'), Decimal('7.50'), Decimal('0.15')),
    'gemini-3.6-flash': (date(2027, 1, 1), Decimal('1.50'), Decimal('7.50'), Decimal('0.15')),
}

# Gemini 4 bills input it writes to its cache at 1.25x from this day, and reports no count of
# it. A prompt long enough to be cached is billed as if all its uncached input were written:
# at most the uncached tail over, never under.
GEMINI_CACHE_WRITES_FROM = date(2027, 1, 12)
GEMINI_CACHE_MIN_PROMPT = 4096
GEMINI_CACHE_WRITERS = frozenset(
    ('gemini-4-carbon', 'gemini-4-neon', 'gemini-4-hydrogen', 'gemini-helium')
)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def rates(model: str) -> tuple[Decimal, Decimal, Decimal]:
    """Today's (input, output, cache read) $/MTok for a model in MODEL_PRICING."""
    change = PRICE_CHANGES.get(model)
    if change and _today() >= change[0]:
        return change[1:]
    input_rate, output_rate = MODEL_PRICING[model]
    return input_rate, output_rate, MODEL_CACHE_READ_PRICING.get(model, input_rate)


def compute_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
    cache_write_tokens: int = 0,
    provider: str = '',
) -> Decimal | None:
    """Return cost in USD as a Decimal, or None if the model is not in MODEL_PRICING.

    `cached_input_tokens` and `cache_write_tokens` are SUBSETS of input_tokens (the codex
    usage shape): the read part is billed once at the cache-read rate when known, the
    written part once at the cache-write rate when known, else both at the full input
    rate. Defaults of 0 keep every existing call byte-identical.

    A model on the user's own server (`endpoint/<name>`) costs Varic nothing: 0, unlooked-up.

    `provider` is the one the call ran on, where the caller holds it: an id no row prices that
    ran on a gateway is the gateway's own form of its model (`openai/gpt-4o-mini` on
    OpenRouter), unpriced by design like its stored form, and says nothing in the log."""
    if model.startswith('endpoint/'):
        return Decimal('0')
    if provider_for(model) in NAMESPACES:
        return None  # a gateway's model is billed by the gateway, at a price not held here
    if model not in MODEL_PRICING:
        if provider not in NAMESPACES:
            logger.warning(f'Unknown model for pricing: {model}')
        return None
    input_rate, output_rate, read_rate = rates(model)
    cached = min(max(cached_input_tokens or 0, 0), input_tokens)
    written = min(max(cache_write_tokens or 0, 0), input_tokens - cached)
    write_rate = MODEL_CACHE_WRITE_PRICING.get(model, input_rate)
    if (
        model in GEMINI_CACHE_WRITERS
        and input_tokens >= GEMINI_CACHE_MIN_PROMPT
        and _today() >= GEMINI_CACHE_WRITES_FROM
    ):
        input_rate *= Decimal('1.25')
    cost = (
        (input_tokens - cached - written) * input_rate
        + cached * read_rate
        + written * write_rate
        + output_tokens * output_rate
    ) / Decimal('1_000_000')
    return cost
