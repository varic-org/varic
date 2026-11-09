"""Smart query — turn a natural-language request into a reviewable SQL SELECT.

Build-time, not per-run (the council's call): the user describes what to fetch,
we introspect the connection's schema and ask an LLM for ONE read-only SELECT,
then hand it back for the user to review/edit and freeze into the query node. The
frozen SQL is what runs — never a per-run LLM call. Read-only is enforced again at
the connector when the node executes.
"""

import re

_SCHEMA_SQL = (
    'SELECT table_name, column_name, data_type '
    'FROM information_schema.columns '
    "WHERE table_schema = 'public' "
    'ORDER BY table_name, ordinal_position'
)

_WRITE_KEYWORDS = (
    'insert',
    'update',
    'delete',
    'drop',
    'alter',
    'truncate',
    'create',
    'grant',
    'revoke',
    'merge',
    'replace',
    'comment on',
)


def introspect_schema(backend, *, max_tables=80, max_chars=8000):
    """Return a compact `table(col type, ...)` description of the public schema.
    Names only — no row data ever leaves the database."""
    rows = backend.run_sql(_SCHEMA_SQL, read_only=True, limit=4000)
    tables: dict[str, list[str]] = {}
    for r in rows:
        tables.setdefault(r['table_name'], []).append(f'{r["column_name"]} {r["data_type"]}')
    lines = [f'{t}({", ".join(cols)})' for t, cols in list(tables.items())[:max_tables]]
    return '\n'.join(lines)[:max_chars]


def strip_sql(text: str) -> str:
    """Pull a bare SQL statement out of whatever the model returned (markdown
    fences, a leading 'sql' tag, stray backticks)."""
    s = text.strip()
    if s.startswith('```'):
        s = s[3:]
        if s[:3].lower() == 'sql':
            s = s[3:]
        if s.endswith('```'):
            s = s[:-3]
    s = s.strip().strip('`').strip()
    if s.lower().startswith('sql\n'):
        s = s[4:]
    return s.strip().rstrip(';').strip()


def is_safe_select(sql: str) -> bool:
    """True only if `sql` is a single read-only SELECT/CTE with no write verbs."""
    low = sql.lower().strip()
    if not (low.startswith('select') or low.startswith('with')):
        return False
    if ';' in sql.strip().rstrip(';'):  # reject stacked statements
        return False
    return not any(re.search(rf'\b{re.escape(w)}\b', low) for w in _WRITE_KEYWORDS)


def generate_sql(call, model, prompt: str, schema: str) -> str:
    """Ask the model for ONE read-only SELECT against `schema`. Returns the bare
    SQL (unchecked — callers should run `is_safe_select`). `call` and `model` are
    `model_access.for_call`'s: the project default's cheap tier, on its own vendor."""
    system = (
        'You translate a natural-language request into ONE read-only PostgreSQL '
        'SELECT against the given schema. Rules:\n'
        '- Output ONLY the SQL. No prose, no explanation, no markdown fences.\n'
        '- SELECT (or WITH ... SELECT) only. Never INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE/CREATE.\n'
        '- Use only tables and columns that appear in the schema.\n'
        '- Add a sensible LIMIT (<= 500) when the request implies a list of rows.\n'
        '- One statement only; no semicolons that start a second statement.'
    )
    user = f'SCHEMA:\n{schema}\n\nREQUEST:\n{prompt}\n\nSQL:'
    return strip_sql(call.complete(model, system, user, max_tokens=500)[0])
