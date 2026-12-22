# The prompt and tool-definition constants of chat, shared by both planes.

# Twinned VERBATIM with services/backend/devtools/api/__init__.py — one wording for the
# grep tool across the local and cloud planes (test_grep_honesty asserts it).
_GREP_TOOL_DESCRIPTION = (
    'Search the codebase for a substring or regular expression. '
    "Returns up to 50 matching lines formatted as 'path:line: content'. "
    'The search is BOUNDED — it walks a pruned subset of the tree within a time '
    "budget — so '[no matches]' means 'nothing in what was searched', never "
    "'absent from the repository'. Use `path` to scope the walk to a "
    'subdirectory: it is dramatically faster on a large repo and is the right '
    'move when a whole-repo search times out or you already know roughly where '
    'the code lives.'
)
_GREP_EXTENSION_ARG_DESCRIPTION = (
    "Optional file extension filter. Any ordinary spelling works: 'py', '.py', "
    "'*.py', or a comma list like 'ts,tsx'. When omitted, all text files are "
    'searched. Narrowing it can hide a match that exists in another file type — '
    'drop it before concluding something is absent.'
)
_GREP_PATH_ARG_DESCRIPTION = (
    'Optional subdirectory to search, relative to the project root, e.g. '
    "'frontend' or 'src/components'. Restricts the walk to that subtree, which "
    'is far cheaper than a whole-repo search. When omitted, the whole project is '
    'searched. A path outside the project is refused.'
)

# NOTE: there is no CHAT_TOOL_DEFINITIONS here any more. This module used to carry a
# copy of the backend's Anthropic-format tool list, and NOTHING imported it — the local
# plane registers its tools through the Agent SDK's `@tool` decorator in
# llm/agent_sdk.py. A round-2 review found the gate comparing that dead copy against the
# cloud's live one, so dropping `path` from the registration that actually ships stayed
# green. A decoy the gate guards instead of the real thing is worse than no test.
# The three description constants above ARE live: agent_sdk imports _GREP_TOOL_DESCRIPTION.

# 40, matching preview's argued-in-repo number (preview.py _AGENT_EDIT_TOOL_CAP:
# "searching is the job... a cap that bites mid-search produces a confident
# half-edit"). Held at 5 until the live pipe existed — a 40-call turn behind a
# buffer-everything SSE stream was minutes of silence; with live statuses, the
# ceiling (VARIC_CHAT_TURN_CEILING_S) bounds the runaway, not this number.
# 100 since 2026-12-08 (40 ran out mid-search).
# KEEP IN SYNC with the cloud twin (services/backend/devtools/api/chat_tools.py) — nothing
# ties the two constants together, so raise both or they drift.
_TOOL_CALL_CAP = 100
