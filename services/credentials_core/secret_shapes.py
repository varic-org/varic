"""Shapes of strings that are credentials: one list for every place that must never echo or
store one — agents' memory and box checks, and Test server's evidence (`checks.redact`).
Lives here because credentials are this package's subject; `agents_core.secret_shapes`
re-exports it."""

import re

NAME = r'KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL'
#: Git host tokens, chat-app tokens, model API keys (OpenAI and Anthropic `sk-`, Google `AIza`),
#: Varic's job tokens, JWTs (a ChatGPT sign-in), cloud access keys, bearer headers.
SHAPES = (
    r'\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,})\b',
    r'\bxox[abprs]-[\w-]{10,}\b',
    r'\bsk-[\w-]{20,}\b',
    r'\bvjt_[\w-]{20,}',
    r'\bAIza[\w-]{30,}',
    r'\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+',
    r'\bAKIA[0-9A-Z]{16}\b',
    r'(?i:bearer)\s+[\w.~+/-]{20,}=*',
)
SHAPE = re.compile('|'.join(SHAPES))
