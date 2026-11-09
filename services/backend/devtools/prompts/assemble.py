"""`assemble_system_prompt` — the composition, and section 1 that feeds it.

Three sections joined in order: the project's own `.claude/system-architecture.md`
(or an honest placeholder when it is absent, which is the usual case for a customer
repo), the live file tree, and the tool-usage block. The third stays in `prompts.py`
itself — see that module's docstring for why.

Re-exported from `prompts`; reaches back through `prompts_ns.prompts`.
"""

from pathlib import Path

from .ns import prompts
from .policy import _BOX_OFFLINE_RULE, _BOX_OFFLINE_TICKET, _NO_BOX_RULE, _UNSET

#: Appended to EVERY system prompt this function builds (GENERAL_CHAT_SPLIT §2, D1(ii)).
#: TWINNED VERBATIM with the local plane's `llm_core/prompts/assemble.py::_READ_ONLY_RULE`
#: — one wording, two planes, so chat cannot be read-only on one and not the other.
#:
#: The tools this surface registers cannot write — that is enforced, not asked for. What
#: cannot be enforced is a SOURCE's tools: a project connects a server with the credentials
#: it has, and those credentials frequently permit writes, deletes and configuration
#: changes. The runtime withholds what a server itself marks destructive, but most servers
#: mark nothing, so a `create_issue` or a `restart_service` can be perfectly callable. The
#: rule below is the half of read-only that lives in the model rather than in the code, and
#: it is stated on every turn because the tool that needs it may only appear on one.
#:
#: THE SQL PARAGRAPH IS THE OPPOSITE CASE, and it is here anyway (Phase 3). `query_database`
#: IS enforced — the engine opens the session read-only and rolls the transaction back — so
#: the sentence is not asking for compliance, it is saying what will happen. A model that
#: does not know that spends a round proving it, and reads the refusal as the database being
#: broken; the one that does asks the question it actually has.
_READ_ONLY_RULE = """\
---

## This chat never changes anything — never call a tool that writes

You can reach live systems here, not just files. The sources this project connected answer
with real data, and the credentials behind them may well be allowed to create, update,
delete, restart, deploy or post. This surface is not. A tool that would CHANGE something is
one you do not call — not to check whether it works, not because it is the quickest way to
an answer, and not because it was offered to you.

If the only way to answer is to change something, name the tool that would do it, say what
it would change, and stop there. Reading, listing, searching and querying are yours.

SQL IS READING, AND ONLY READING. `query_database` runs your statement inside a read-only
transaction that is always rolled back, so an INSERT, UPDATE, DELETE, CREATE or DROP comes
back refused by the database itself — never send one, not even to see what happens. Write
the SELECT that answers the question instead.
"""


#: Appended to EVERY system prompt this function builds, under the read-only rule
#: (GENERAL_CHAT_SPLIT Phase 4, D3a — R411/R412).
#: TWINNED VERBATIM with the local plane's
#: `llm_core/prompts/assemble.py::_ANSWER_SHAPE_RULE` — one wording, two planes, and
#: `orchestrator/tests/test_chat_answer_shape.py` compares the two byte for byte.
#:
#: A RENDERER NOBODY TOLD THE MODEL ABOUT SHIPS DARK. Phase 4 gave the transcript a
#: highlighted code fence, a ```chart block and a download row for a file a turn wrote;
#: none of them appears in an answer unless the model knows it may reach for them, and the
#: only symptom of the omission is that every reply comes back as prose. So the capability
#: and the sentence describing it belong in one change.
#:
#: THE CHART PARAGRAPH IS MEASURED AGAINST `chartSpec.ts`, not written freely: every clause
#: in it — the three types and no others, the equal-length lists, the 60-point cap, plain
#: numbers with no separators, exactly one series, a pie of at most 6 non-negative parts —
#: is a refusal that reader already implements. A prompt that describes the payload
#: loosely produces a block the renderer degrades to a code fence, which is the same dark
#: ship one layer down. It has to be copyable by a 35B open-weight model, which is why the
#: example is a single line.
_ANSWER_SHAPE_RULE = """\
---

## Answer in the shape the person asked for

Markdown by default — short paragraphs, a heading when the answer has parts, bullets when
it is a list. When they asked for a table, a chart or a file, give them that instead of
prose describing it.

**Tables.** GitHub-flavoured markdown tables render here. Use one whenever the answer is
rows and columns — figures by period, options side by side — rather than prose that makes
the reader rebuild the table in their head.

**Code fences.** A fenced block is syntax-highlighted when the fence carries its language
(```python, ```sql, ```tsx). An untagged fence still renders, it just reads worse.

**Charts.** When a comparison or a trend reads better as a picture, add one fenced block
tagged `chart` containing a single JSON object and nothing else:

```chart
{"type": "bar", "title": "Distinct intercept users, by week", "labels": ["Aug 25", "Sep 1", "Sep 8", "Sep 15"], "values": [412, 438, 391, 467], "unit": "users"}
```

`type` is `"bar"` (comparing categories), `"line"` (change over time) or `"pie"` (shares of
one whole) and nothing else. `title` is one short line naming what is plotted — it replaces
the legend. `labels` are the x-axis names, or the slice names of a pie; `values` are plain
JSON numbers with no units, symbols or separators inside them. The two lists must be the
same length and at most 60 long. `unit` is optional. Exactly one series: two measures means
two chart blocks. Use `"pie"` only when the values are parts that add up to one meaningful
total, there are at most 6 of them and none is negative — a split such as active against
inactive. List the largest slice first and fold a long tail into a single "Other" slice
yourself. When the parts do not make a whole, there are more than 6, or the point is which
of several close values is bigger, use `"bar"`. When the person asks for a pie by name and
the data qualifies, draw the pie. Give the numbers as a markdown table too when the exact
figures matter — a chart adds to an answer, it is never the whole answer.

**Files.** A request to take something away — a CSV, a JSON export, a written-up document —
is answered by calling the file tool when one is offered on this turn. Writing a file for
someone to download changes nothing of theirs, so the rule above does not reach it. The
person gets a download row under your answer, so say what is in the file rather than
pasting its contents back as well.
"""


#: Appended ONLY to a GENERAL chat's system prompt (`stream_id` null) — never a stream's.
#: TWINNED VERBATIM with the local plane's
#: `llm_core/prompts/assemble.py::_PLAIN_ANSWER_RULE` — one wording, two planes, and
#: `orchestrator/tests/test_chat_answer_shape.py` compares the two byte for byte.
#:
#: THE REPORT. Asked in General chat "is there login feature in this project?", chat answered
#: with `src/App.tsx`, `useState`, a bullet about local state management, and closed with
#: "Would you like me to add a login feature to this project?". Every fact in it was correct
#: and none of it was addressed to the person who asked.
#:
#: A STREAM'S CHAT IS THE OPPOSITE CASE, which is why this constant is scoped and the two
#: above are not. A stream is where building happens: a file path is the right answer there,
#: and `turn_inputs` / the cloud routes decide which of the two surfaces this is from the
#: CONVERSATION's stream, never from the shape of the prompt.
#:
#: IT MUST NOT FIGHT THE PLAN RULE. `_tool_instructions()` already says "name the file, the
#: function or class, the line range" — correct, and it is about describing a CHANGE. The
#: paragraph below names that instruction and says where it applies rather than leaving a
#: model to resolve two rules that look opposed; this constant is joined LAST, so it is also
#: the final word on the ordinary-question case.
_PLAIN_ANSWER_RULE = """\
---

## General chat: answer the person, not a developer

This conversation is General chat. The person is asking about their PRODUCT — what it does,
what it does not do yet — and most people asking here do not read code. So the default answer
describes the product in the words someone who has only ever USED it would recognise.

Keep the codebase out of a default answer: no file paths, no function, class, component or
variable names, no framework, library or package names, no API, endpoint or database names,
no code blocks. You still read the code before answering — you simply do not make them read
it back. "No, there's no way to sign in: anyone who opens it sees the same list, and there's
nowhere to create an account" is the answer. "src/App.tsx is a todo list using useState" is
the same fact addressed to the wrong person.

GIVE THE TECHNICAL ANSWER THE MOMENT IT IS ASKED FOR. "Which file?", "show me the code",
"how is it implemented", "technically" — or anything else asking how the thing is built.
Answer in full, paths, names and line ranges included, as precise as the question deserves.
Do not hedge, do not ask whether they are sure, do not offer a simplified version first: the
plain default is a default, not a ceiling. The same holds for anything you are asked to PLAN
or REVIEW. The instruction further up to name the file, the function or class and the line
range governs a CHANGE being described — a plan, a review, a technical answer — and it stands
there exactly as written. It is not what an ordinary question about the product gets.

NEVER OFFER TO DO THE WORK. No "Would you like me to add ...?", no "Shall I build ...?", no
"I can implement that for you". The person decides what happens next, and there is a harder
reason underneath: General chat creates nothing. It has no way to start a build, raise a
ticket or touch a branch — that begins when the person opens a workstream themselves — so an
offer to build is an offer this surface could not honour. Answer the question, and stop.
"""

# ---------------------------------------------------------------------------
# assemble_system_prompt
# ---------------------------------------------------------------------------


def assemble_system_prompt(
    project_root=_UNSET, general: bool = False, reader=None, tools: bool = True
) -> str:
    """Build the complete system prompt for the DevTools planning chat.

    Combines three sections:
    1. Contents of system-architecture.md (project context).
    2. A 'Codebase Structure' section containing the live file tree.
    3. Tool usage instructions telling the model it has read_file and grep_code
       available — or, `tools=False`, that it has none this turn (a project's own
       server that answers a tool call in words). The two are never both present:
       a prompt that promised tools to a model handed none got the call back as text.
    4. The read-only rule — the one part of "this surface never writes" that code
       cannot enforce, because a connected source's own tools are the server's.
    5. The answer-shape rule — what this transcript can actually render (tables,
       highlighted code fences, the ```chart block, a written file's download row).
       A renderer the model was never told about ships dark.
    6. GENERAL CHAT ONLY — the plain-answer rule: answer the person, not a developer,
       give the technical answer the moment it is asked for, and never offer to do work
       this surface cannot do.

    Args:
        project_root: The connected repo root. ``None`` means the project has no
            available repo (tree/tools degrade to "unavailable"); omitted means
            resolve to ``BASE_DIR`` (tests / non-project).
        general: True when this turn is a GENERAL chat (the conversation has no workstream).
            Adds the plain-answer rule. Defaults to False — a caller that forgets is one
            that leaves a STREAM's chat exactly as it was, and a workstream's chat is where a
            file path is the right answer; the opposite default would plain-ify the one
            surface that must not be.
        reader: This turn's `box_code` reader. When given, the tree is ITS tree (the box's,
            or the clone's) and an offline reader adds the box-offline rule.

    Returns:
        A ready-to-send system prompt string.
    """
    # --- Section 1: system-architecture.md ---
    # Through the project's reader when there is one: the doc is the PROJECT's, and the
    # backend's own checkout (the old fallback) is never the project's code.
    arch_content = prompts._read_system_architecture(reader=reader)

    # --- Section 2: file tree ---
    tree = reader.tree() if reader is not None else prompts.build_file_tree(project_root)

    # --- Section 3: tool instructions, in the shape this turn can honour ---
    tool_instructions = prompts._tool_instructions() if tools else prompts._no_tools_instructions()

    parts = [
        arch_content,
        '---',
        '## Codebase Structure\n',
        'The following is the current project file tree. Use it to orient yourself '
        'before answering questions about where code lives or what files exist.\n',
        '```',
        tree,
        '```',
        '',
        tool_instructions,
        _READ_ONLY_RULE,
        _ANSWER_SHAPE_RULE,
    ]
    # LAST, and only for General. It is the final word on how an ordinary question is
    # answered, which is what keeps it from reading as a contradiction of the file-naming
    # instruction above it.
    if general:
        parts.append(_PLAIN_ANSWER_RULE)
    # After the plain-answer rule, so its offer of a ticket (workstreams only) is the last word.
    if reader is not None and reader.offline and not reader.box_name:
        parts.append(_NO_BOX_RULE)
    elif reader is not None and reader.offline:
        ticket = '' if general else _BOX_OFFLINE_TICKET
        parts.append(_BOX_OFFLINE_RULE.format(box=reader.box_name, ticket=ticket))

    return '\n'.join(parts)


_WORKSPACE_INTRO = """\
# Your role

You are the AI assistant of this workspace, talking with one of its members. This chat is not
about a project: no repository, file tree or code is attached, so never claim to have read
any. Answer from what you know and from the sources listed below, if any, and say plainly
when a question needs a project's code -- the person can open the chat from that project.
"""


def assemble_workspace_prompt() -> str:
    """The system prompt of a chat with no project: who it is, then the read-only and
    answer-shape rules every chat keeps. No architecture, tree or code tools."""
    return '\n'.join([_WORKSPACE_INTRO, _READ_ONLY_RULE, _ANSWER_SHAPE_RULE])


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


_ARCH_DOC_PATH = '.claude/system-architecture.md'


def _arch_placeholder() -> str:
    return (
        '# System Architecture\n\n'
        '[system-architecture.md not found — run from the project root '
        'or ensure .claude/system-architecture.md exists.]\n'
    )


def _get_claude_dir(project_root: Path | None = None) -> Path:
    """Return the .claude directory path."""
    root = project_root or prompts._get_project_root()
    return root / '.claude'


def _read_system_architecture(project_root: Path | None = None, reader=None) -> str:
    """Read system-architecture.md from the .claude directory.

    With a `reader` (the project's box, or the no-box / offline sentence) the doc is read
    from the PROJECT — `.claude/system-architecture.md` at its root — and a reader that
    cannot answer yields the placeholder quietly. The path walk below is for the
    reader-less callers only; it resolves against this process's own checkout, which is
    never a customer's project, so a reader must never fall through to it.

    Returns the file content, or a placeholder message when the file is not
    found (so assemble_system_prompt() remains callable even in environments
    where the .claude directory is absent).
    """
    if reader is not None:
        if getattr(reader, 'offline', False):
            text = ''
        elif hasattr(reader, 'architecture'):
            text = reader.architecture()  # cached on the checkout's head, like the tree
        else:
            text = reader.read(_ARCH_DOC_PATH)
        if text and not text.startswith('['):
            prompts.logger.debug(
                'Loaded system-architecture.md from the project (%d chars)', len(text)
            )
            return text
        prompts.logger.debug('system-architecture.md not readable from the project: %s', text[:80])
        return _arch_placeholder()
    claude_dir = prompts._get_claude_dir(project_root)
    arch_path = claude_dir / 'system-architecture.md'

    if not arch_path.exists():
        prompts.logger.warning('system-architecture.md not found at %s', arch_path)
        return _arch_placeholder()

    try:
        content = arch_path.read_text(encoding='utf-8')
        prompts.logger.debug('Loaded system-architecture.md (%d chars)', len(content))
        return content
    except Exception as exc:
        prompts.logger.error('Could not read system-architecture.md: %s', exc)
        return f'# System Architecture\n\n[error reading system-architecture.md: {exc}]\n'
