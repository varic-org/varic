"""What the model is TOLD about its sources, and the two output fields it is not the
authority on — the same function on every vendor and every plane (R330).

Moved from `agentbuilder/agent_sources.py`, minus the reply composer: `with_facts` here
performs the `not_reached[]` overwrite and the confidence clamp and emits
`confidence_capped`; each plane then composes its own reply (`debug_reply.with_report`,
which is mirrored per plane and stays where it is). `emit` is a plain callable so the
function knows nothing about a trace context, a celery task or an orchestrator run.
"""

#: The output contract's confidence values, weakest first. The TOP one is the only one a
#: reader treats as settled, which is why an incomplete investigation may not reach it.
CONFIDENCE = ('plausible', 'confirmed')

#: Said when a turn can read two or more databases (`brief`, `devtools.agents_sources.brief`).
SPLIT = (
    'THE DATA MAY BE SPLIT across those sources and databases. For a count, a sum, a ranking '
    'or a "who/which most" question, find every one that could hold part of it (the code and '
    'the names say which store holds what), read each, and combine them. Name any you did not '
    'check. Count a row only if its own status says it belongs in what was asked.'
)


def brief(
    sources,
    unreached,
    knowledge='',
    repo='',
    can_list=False,
    refused=(),
    prompted=False,
    databases='',
    outputs=False,
    github='',
):
    """What the model is TOLD about what it can reach, as system text.

    FIVE jobs, the last two only on a read-only chat turn: `refused` names the tools the
    servers declared and this turn WITHHELD (`SourcesRuntime.refused()`), for the same
    reason `unreached` exists — a capability that is silently absent comes back as a
    confident false claim about what the model could not do.

    It names what the step can ask, so the model does not have to discover its
    own tools by trying them. It names what it CANNOT ask, with the reason — because a
    model that does not know a source is missing writes a diagnosis that reads complete,
    and the honesty of the whole feature rests on that gap being visible in the prose as
    well as in the fields. And it names THE REPOSITORY.

    WHY THE REPO LINE EXISTS. On the first run against two real vendor servers the step
    diagnosed the outage correctly from telemetry alone and then wrote, in the field the
    coding step binds: *"exact file/line not verifiable — no source repository is
    accessible in this environment, only telemetry"*. It had `read_file` and a readable
    repo the whole time and never called it once. The brief had told it what it could ASK
    and said nothing about what it could READ, so it inferred it could read nothing — and
    an unstated capability came back as a confident false claim about its own limits.

    WHY `can_list` CHANGES THE SENTENCE AND NOT JUST ADDS ONE. The no-list wording ends
    "try another rather than concluding you have no access" — which, for a step whose only
    tool is `read_file`, is the best advice available and was written for a real failure.
    For a step that CAN list, it is an instruction to keep guessing, and that is exactly
    what the Slack lane did on `checkout-sim`: right directories, wrong filenames, budget
    gone, answer paraphrased out of README.md. So the advice is replaced rather than
    supplemented. The no-list branch stays byte-identical: a step without the tool must
    not be told to use it.
    """
    lines = []
    if repo and can_list:
        lines.append(
            f'THE CODE is in {repo}, and you can read it. `list_files` shows you what is '
            'ACTUALLY there — call it first whenever you do not already know a path, '
            'because a guessed path costs a tool call and tells you nothing. `read_file` '
            'then returns one file by path. Use them to CONFIRM or KILL what the sources '
            'suggest — a stack trace or a column name from telemetry gives you the path to '
            'open. Report `file:line` where you have seen the line. If a path is not there '
            'the error says so and names it: LIST the folder rather than guessing again. '
            'Never say the code was unavailable without having listed it.'
        )
    elif repo:
        lines.append(
            f'THE CODE is in {repo}, and you can read it: `read_file` returns one file at '
            'a time by path. Use it to CONFIRM or KILL what the sources suggest — a stack '
            'trace or a column name from telemetry gives you the path to open. Report '
            '`file:line` where you have seen the line. If a path is not there, the error '
            'says so and names the path: try another rather than concluding you have no '
            'access. Never say the code was unavailable without having tried.'
        )
    if sources:
        lines.append(
            'SOURCES you may ask, by name: '
            + ', '.join(s['name'] for s in sources)
            + '. Ask them before reading code where they can answer faster, and name the '
            'source beside each piece of evidence you report.'
        )
    if unreached:
        lines.append(
            'SOURCES YOU CANNOT ASK on this run, and why: '
            + '; '.join(f'{u["name"]} ({u["reason"]})' for u in unreached)
            + '. Say what you could not check and why. A diagnosis built on part of the '
            'picture must not read like one built on all of it. A source listed here was '
            'never called and returned nothing: never write a result, a quote or a count '
            "for it — write 'not checked' in its place."
        )
    if refused:
        lines.append(
            'TOOLS WITHHELD from those sources, and why: '
            + '; '.join(f'{r["name"]} ({r["reason"]})' for r in refused)
            + '. This turn is read-only. Do not describe a tool listed here as unavailable '
            'or broken — it exists and was withheld on purpose. If the question needs one, '
            'say which and stop.'
        )
    hosted = [s for s in sources or () if s.get('engine')]
    if hosted:
        # e2e C4: a MongoDB source sat in the SOURCES list beside Sentry-like servers while
        # the SQL ones had a DATABASES line, and a small model read only the SQL ones. Named
        # here, all of a project's databases read as one list.
        lines.append(
            'DATABASES reached as sources, by name: '
            + ', '.join(f'{s["name"]} ({s["engine"]})' for s in hosted)
            + '. They hold records like any database: query them through `source_call`.'
        )
    if databases:
        # NAMED BESIDE THE SOURCES, not inside them, and for the same reason `unreached`
        # is named: a database the model is not told about is one it answers around,
        # reasoning from the schema in the code about numbers only the data has. The text
        # is `integrations.database.chat_tool.describe` — the tool's own words, so what the
        # model is promised and what the tool does cannot be written twice.
        lines.append(databases)
    if _stores(sources, databases) > 1:
        # e2e C4, three runs, two models: "best customer and what they paid" lived in
        # billing (SQL) AND orders (MongoDB). Each run read one or two of the three and
        # answered as if that was all of it — told what it COULD ask, never that one
        # answer may need several of them.
        lines.append(SPLIT)
    if github:
        # The connected GitHub account is one of `sources`; this says what it IS, in the
        # source's own words (`github_chat.brief`), so a question about "this repo" becomes
        # a lookup instead of "no repository is attached".
        lines.append(github)
    if prompted and (sources or databases or outputs):
        # `outputs` IS A BOOL, NOT A LINE, and it is here for one reason: on a server with
        # no tool-calling wire the protocol IS the only channel a tool can travel, and
        # `write_output` is offered on every chat turn including one on a project with no
        # connection at all. Without it that turn would be the silent withdrawal Phase 2c
        # deleted — asked for a file and unable to say why there is none. It adds NO line
        # of its own: nothing about writing a file needs saying on a wire that can carry
        # the tool, because the tool's own schema says it.
        #
        # HOW, beside WHICH. A model told which sources it may ask and not how to ask
        # them is told nothing it can act on — and on a server with no tool-calling
        # wire there is no other channel for the instruction (Phase 2c).
        #
        # IT SITS BELOW BOTH LISTS, not inside the sources one, because a project whose
        # only connection is a DATABASE has the same problem and the same answer: the
        # protocol names whichever of the two kinds this turn actually has.
        from .prompted import protocol

        lines.append(
            protocol(databases=bool(databases), sources=bool(sources), outputs=bool(outputs))
        )
    if knowledge:
        lines.append(knowledge)
    return '\n\n'.join(lines)


def account(runtime, database=None, outputs=None, web=None):
    """What the READER is told about this turn's sources — `brief`'s twin, read off the
    same runtime at the END of the turn instead of the start (R410).

    `brief` tells the MODEL what it may ask; this tells the PERSON what happened. Both come
    off one runtime, so the answer's account and the instructions the answer was written
    under can never disagree.

      - `used`      — the servers this turn CALLED and that were still answering when it
                      ended. Offered and never called is not consulted: a database a
                      person sees under "Sources consulted" is one the answer read, the
                      same rule a connected SQL database and the web follow. ALWAYS
                      present: `[]` is a real value ("this project has sources and this
                      turn consulted none"), which is why the caller decides the key's
                      PRESENCE and this function never omits it.
      - `refused`   — the tools the servers declared and this turn withheld, by name and
                      reason. A capability that is silently absent comes back as a
                      confident false claim about what could not be done — same reason
                      `brief` names them to the model.
      - `unreached` — the sources that could not be asked, resolver drops first, the
                      runtime's own (handshake and mid-turn) after. A dropped server leaves
                      `used` the instant it is dropped, so without this line an answer built
                      on fewer sources than the person ticked says nothing about it.
      - `protocol`  — HOW the model asked, when that was not the native tool-calling wire:
                      `{'name': 'prompted', 'reason': …, 'followed': bool}`. A prompted
                      answer's reliability is not a native one's, and a person reading a
                      number off it deserves to know which way it came. ABSENT means
                      native, which is every turn that shipped before Phase 2c.
      - `calls`     — one row per call, in order, naming its source, the SERVER's own tool
                      name and what it cost. Straight off the budget's log: the runtime has
                      counted this once already, and a second count is two numbers about one
                      turn waiting to disagree.

    EVERY KEY BUT `used` IS OMITTED WHEN EMPTY, and that is the contract, not a tidiness:
    a turn with nothing to report emits exactly the `{'used': [...]}` frame that shipped
    before this existed, so no byte-pinned done frame moves and no reader is handed three
    empty lists to render.

    `database` IS THE PROJECT'S CONNECTED DATABASES (`integrations.database.chat_tool.
    Databases`), or None. A database read joins the SAME three lists rather than opening a
    second channel, and that is a decision about what the reader is being told: the key
    answers "where did this answer's data come from", a connected database is one of those
    places, and a person reading a number wants one list, not two surfaces to compare. The
    call it contributes names the connection and says `read-only query`, which is the fact
    that matters about it. Nothing on the frontend changes — `sourcesRows` renders it as
    "app db · read-only query · 1 call · 0.2 s" with no code that knows what a database is.

    EITHER MAY BE None. A project can have a database and no dialable source, or the other
    way round, so the account is assembled from whichever of the two the turn actually had.

    `outputs` IS THE TURN'S OWN FILES (`llm_core.outputs.Outputs`), or None, and it adds
    ONE key: `files`. It is here rather than in a channel of its own because this key
    already answers "what did this turn do besides write prose", and a person who has just
    been told there is a download looks in one place for it. Each entry is the attachment
    shape the transcript uses — `id`, `kind`, `media_type`, `name`, `size`, `url` — so the
    live frame and a reload describe the same file with the same fields. A file the store
    REFUSED is an entry with `name` and `error` and no url, because the model has already
    told the person it exists and a link that is merely absent is the one failure this
    feature cannot have.

    `web` IS THE TURN'S WEB TOOLS (`llm_core.web.Web`), or None, and joins the same three
    lists exactly as a database does: `Web` in `used` once a search or a page answered, its
    calls as `search` / `read <host>`, and `Web` in `unreached` when every call failed.
    """
    calls = list(runtime.call_log()) if runtime is not None else []
    called = {c['source'] for c in calls}
    names = [n for n in runtime.names() if n in called] if runtime is not None else []
    refused = (
        [{'name': r['name'], 'reason': r['reason']} for r in runtime.refused()]
        if runtime is not None
        else []
    )
    unreached = (
        [{'name': u['name'], 'reason': u['reason']} for u in runtime.unreached()]
        if runtime is not None
        else []
    )
    protocol = runtime.protocol() if runtime is not None else None
    if outputs is not None:
        protocol = protocol or outputs.protocol()
    if database is not None:
        protocol = protocol or database.protocol()
        names += [n for n in database.names() if n not in names]
        unreached += database.unreached()
        calls += database.call_log()
    if web is not None:
        names += [n for n in web.names() if n not in names]
        unreached += web.unreached()
        calls += web.call_log()
    out = {'used': names}
    if refused:
        out['refused'] = refused
    if unreached:
        out['unreached'] = unreached
    if protocol:
        out['protocol'] = protocol
    if calls:
        out['calls'] = calls
    files = outputs.files() if outputs is not None else []
    if files:
        out['files'] = files
    return out


def with_facts(out, unreached, emit):
    """The step's output, with the two things the MODEL is not the authority on.

    `not_reached` is OURS, not the model's. A model cannot know that a connection was
    turned off in Integrations, that a grant expired, or that a server refused the
    handshake — and a required field it has to guess at is a field that will be
    confidently wrong. So the resolver's and the runtime's own list is written over
    whatever the reply said.

    `confidence` is CLAMPED rather than refused. It may not take its top value while
    `not_reached[]` is non-empty; enforcing that by failing the parse would throw away a
    real investigation over one word, and enforcing it by asking the model again would be
    asking it to agree about a fact it cannot see. Clamping is deterministic, and it is
    REPORTED, so the reader learns both the finding and why its confidence was capped.
    """
    if not isinstance(out, dict):
        return out
    unreached = list(unreached or [])
    if unreached:
        out = {**out, 'not_reached': [f'{u["name"]} — {u["reason"]}' for u in unreached]}
        got = str(out.get('confidence') or '').strip().lower()
        if got == CONFIDENCE[-1]:
            out['confidence'] = CONFIDENCE[0]
            emit(
                {
                    'kind': 'confidence_capped',
                    'from': CONFIDENCE[-1],
                    'to': CONFIDENCE[0],
                    'not_reached': len(unreached),
                    'note': f'{len(unreached)} source(s) could not be reached, so this '
                    'diagnosis cannot be reported as confirmed',
                }
            )
    elif 'not_reached' in out:
        # Every source answered. Say that positively rather than leaving a field the model
        # may have filled with prose about nothing.
        out = {**out, 'not_reached': []}
    return out


def _stores(sources, databases):
    """How many databases this turn can read: each source with an engine (a database Varic
    hosts), each named SQL one. GitHub, the web and other servers hold no rows to combine.
    The database line is `chat_tool.describe`'s own sentence, its names before the first '. '."""
    named = databases.split('. ', 1)[0].split(': ', 1)[-1] if databases else ''
    hosted = sum(1 for s in sources or () if s.get('engine'))
    return hosted + (len([n for n in named.split(', ') if n]) if named else 0)
