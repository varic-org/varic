import json
from pathlib import Path

from integrations.database import chat_tool as chat_db
from llm_core import web as llm_web
from llm_core.sources import catalog
from llm_core.tools import browser

from . import gate, proxy, rules

HANDLERS = {}
_S = {'type': 'string'}
GROUPS = {
    browser.NAME: [browser.TOOL],
    'slack_search': [
        {'name': 'slack_search', 'description': 'Search messages in Slack conversations the app belongs to.',
         'input_schema': {'type': 'object', 'properties': {'query': _S}, 'required': ['query']}},
    ],
    'slack_read': [
        {'name': 'slack_read_file', 'description': 'Read a private Slack attachment by file ID.',
         'input_schema': {'type': 'object', 'properties': {'file_id': _S}, 'required': ['file_id']}},
        {'name': 'slack_user_info', 'description': 'Look up a Slack user by ID.',
         'input_schema': {'type': 'object', 'properties': {'user': _S}, 'required': ['user']}},
        {'name': 'slack_get_permalink', 'description': 'Get a link to a Slack message by timestamp.',
         'input_schema': {'type': 'object', 'properties': {'channel': _S, 'ts': _S}}},
    ],
    'slack': [
        {'name': 'slack_read_thread', 'description': 'Read the Slack thread you were started in, '
         'oldest first. Pass channel and thread_ts to read another thread.',
         'input_schema': {'type': 'object', 'properties': {'channel': _S, 'thread_ts': _S, 'ts': _S}}},
        {'name': 'slack_read_channel', 'description': "Recent messages in a channel you are in, newest "
         "first. Leave channel out for this thread's channel; pass before (a message ts) to page back.",
         'input_schema': {'type': 'object', 'properties': {'channel': _S, 'before': _S, 'oldest': _S,
                                                           'latest': _S, 'cursor': _S,
                                                           'limit': {'type': 'integer'}}}},
        {'name': 'slack_list_channels', 'description': 'The Slack channels you are in.',
         'input_schema': {'type': 'object', 'properties': {}}},
        {'name': 'slack_react', 'description': 'Add an emoji reaction (a name like "eyes", "thumbsup" '
         'or "white_check_mark", no colons) to a message. Leave channel and ts out to react to the '
         'message you were sent. A message that needs no words (thanks, okay, a confirmation): '
         'react, and answer exactly NOTHING.',
         'input_schema': {'type': 'object', 'properties': {'emoji': _S, 'channel': _S, 'ts': _S},
                          'required': ['emoji']}},
        {'name': 'slack_post', 'description': 'Post a message: leave channel out for your thread, or '
         'name another channel you are in (it says which thread asked). When your final answer is '
         'posted in your thread for you, a message for that thread goes in your answer. People appear as "Name <@U123>"; to notify '
         'someone, write <@U123> (find it with slack_find_user): a plain @name notifies nobody.',
         'input_schema': {'type': 'object', 'properties': {'text': _S, 'channel': _S},
                          'required': ['text']}},
        {'name': 'slack_find_user', 'description': 'Find people in the Slack workspace by name. '
         'Answers each match with the <@U123> that notifies them when written in a message.',
         'input_schema': {'type': 'object', 'properties': {'name': _S}, 'required': ['name']}},
        {'name': 'slack_watch', 'description': 'Keep watching a channel you are in, when someone asks '
         'you to keep an eye on it: each new message there comes to you in one chat, and you reply only '
         "when one needs attention. job says what to look for. Every message reaches you; you decide. "
         "Leave channel out for this thread's channel. Asks the person first.",
         'input_schema': {'type': 'object', 'properties': {'job': _S, 'channel': _S}, 'required': ['job']}},
        {'name': 'slack_unwatch', 'description': 'Stop watching a channel (left out: this thread\'s).',
         'input_schema': {'type': 'object', 'properties': {'channel': _S}}},
    ],
    'teams': [
        {'name': 'teams_read_thread', 'description': 'Read the Teams thread you were started in, '
         'oldest first. Pass channel and message_id (its first post) to read another thread.',
         'input_schema': {'type': 'object', 'properties': {'channel': _S, 'message_id': _S}}},
        {'name': 'teams_read_channel', 'description': "Recent posts in a Teams channel you are in, "
         "newest last. Leave channel out for this thread's channel; a channel is its id or "
         '"Team › Channel".',
         'input_schema': {'type': 'object', 'properties': {'channel': _S,
                                                           'limit': {'type': 'integer'}}}},
        {'name': 'teams_list_channels', 'description': 'The Teams channels you are in, as '
         '"Team › Channel (id)".', 'input_schema': {'type': 'object', 'properties': {}}},
        {'name': 'teams_read_file', 'description': 'Read a file or image sent to you in this Teams '
         'chat, by the file ID its message names.',
         'input_schema': {'type': 'object', 'properties': {'file_id': _S}, 'required': ['file_id']}},
        {'name': 'teams_react', 'description': 'React to a message: like, heart, laugh, surprised, '
         'sad, angry, eyes or check. Leave message_id out to react to the message you were sent. A '
         'message that needs no words (thanks, okay, a confirmation): react, and answer exactly '
         'NOTHING.',
         'input_schema': {'type': 'object', 'properties': {'reaction': _S, 'message_id': _S},
                          'required': ['reaction']}},
        {'name': 'teams_post', 'description': 'Post a message: leave channel out for your thread, '
         'or name another Teams channel you are in (a new post there). When your final answer is '
         'posted in your thread for you, a message for that thread goes in your answer. To notify '
         'someone, write <@id> (find it with teams_find_user): a plain @name notifies nobody.',
         'input_schema': {'type': 'object', 'properties': {'text': _S, 'channel': _S},
                          'required': ['text']}},
        {'name': 'teams_find_user', 'description': 'Find people in the teams you are in by name or '
         'email. Answers each match with the <@id> that notifies them when written in a message.',
         'input_schema': {'type': 'object', 'properties': {'name': _S}, 'required': ['name']}},
        {'name': 'teams_watch', 'description': 'Keep watching a Teams channel you are in, when '
         'someone asks you to keep an eye on it: each new post there comes to you in one chat, and '
         'you reply only when one needs attention. job says what to look for. Leave channel out '
         "for this thread's channel. Asks the person first.",
         'input_schema': {'type': 'object', 'properties': {'job': _S, 'channel': _S}, 'required': ['job']}},
        {'name': 'teams_unwatch', 'description': "Stop watching a Teams channel (left out: this "
         "thread's).", 'input_schema': {'type': 'object', 'properties': {'channel': _S}}},
    ],
    # The apps a run talks in no thread of: it posts in a channel it names.
    'slack_send': [
        {'name': 'slack_list_channels', 'description': 'The Slack channels you are in.',
         'input_schema': {'type': 'object', 'properties': {}}},
        {'name': 'slack_post', 'description': 'Post a message in a Slack channel you are in, by its '
         'name. To notify someone, write <@U123> (find it with slack_find_user): a plain @name '
         'notifies nobody.',
         'input_schema': {'type': 'object', 'properties': {'text': _S, 'channel': _S},
                          'required': ['text', 'channel']}},
        {'name': 'slack_find_user', 'description': 'Find people in the Slack workspace by name. '
         'Answers each match with the <@U123> that notifies them when written in a message.',
         'input_schema': {'type': 'object', 'properties': {'name': _S}, 'required': ['name']}},
    ],
    'teams_send': [
        {'name': 'teams_list_channels', 'description': 'The Teams channels you are in, as '
         '"Team › Channel (id)".', 'input_schema': {'type': 'object', 'properties': {}}},
        {'name': 'teams_post', 'description': 'Post a message in a Teams channel you are in, named '
         '"Team › Channel". To notify someone, write <@id> (find it with teams_find_user): a plain '
         '@name notifies nobody.',
         'input_schema': {'type': 'object', 'properties': {'text': _S, 'channel': _S},
                          'required': ['text', 'channel']}},
        {'name': 'teams_find_user', 'description': 'Find people in the teams you are in by name or '
         'email. Answers each match with the <@id> that notifies them when written in a message.',
         'input_schema': {'type': 'object', 'properties': {'name': _S}, 'required': ['name']}},
    ],
    'jobs': [
        {'name': 'schedule_run', 'description': 'Run yourself again later: to follow up, check '
         'back, remind, wait for something to change, or repeat a task. You cannot wait or come back '
         'on your own, so use this whenever you say you will. action add takes when ("in 30m", "in '
         '2h", "every 15m", "every 2h", "every day at 09:00", "weekdays at 09:00", a cron like "0 9 '
         '* * 1", or an ISO time), prompt (the task that run does, said in full: each run is a fresh '
         'session that knows only this; give the task, not its answer: the run does the work when it '
         'runs), and tz (IANA, for clock times; default UTC). A run cannot schedule more jobs, so to '
         'wait for something (CI, a review, a deploy), make ONE repeating job ("every 5m", the shortest) and cancel '
         'it from its run once the thing happened; a one-time job runs once. Give it a check so it '
         'runs only on change: check_github (a path in your first GitHub repository, e.g. "/pulls/7/reviews?'
         'per_page=100", or "/commits/<branch>/check-runs" for CI), check_url, or check_script: a '
         'bash script run outside your sandbox with the person\'s own logins, to watch several '
         'things or another service (e.g. gh pr view 7 --json reviewDecision,mergeStateStatus; gh pr '
         'checks 7 || true). It is reviewed: it must only read and print output that stays the same '
         'until something changes, and exit 0 also when there is nothing yet (a failing script '
         'never wakes a run). A run is then told what changed. A run that stops its job says so in its answer. after_job (an id) gives each run that job\'s last answer; quiet: true '
         'keeps a job\'s answers out of Slack (for a job another job reads). A run\'s '
         'answer goes to this chat (and its Slack thread); a run with nothing new answers NOTHING. A '
         'repeating job asks the person first. action list shows your jobs; cancel takes an id; note '
         'keeps key and value for the job\'s later runs (an empty value removes it; id defaults to '
         'the job of this run).',
         'input_schema': {'type': 'object', 'properties': {
             'action': {'type': 'string', 'enum': ['add', 'list', 'cancel', 'note']}, 'when': _S,
             'prompt': _S, 'tz': _S, 'check_github': _S, 'check_url': _S, 'check_script': _S,
             'after_job': {'type': 'integer'}, 'quiet': {'type': 'boolean'}, 'id': {'type': 'integer'},
             'key': _S, 'value': _S}}},
        {'name': 'run_in_background', 'description': 'Start a long command (tests, a build, a '
         'script) in your working folder that goes on after your answer; when it ends you get a new '
         'message in this chat with its exit code and output, and your answer to that goes to this '
         'chat (and its Slack thread). It has no internet: to wait on CI or a website, use '
         'schedule_run with a check. action start takes command, note (what to do with the result) '
         'and timeout_minutes (default 60, at most 360); list shows your running ones; stop takes '
         'an id.',
         'input_schema': {'type': 'object', 'properties': {
             'action': {'type': 'string', 'enum': ['start', 'list', 'stop']}, 'command': _S,
             'note': _S, 'timeout_minutes': {'type': 'integer'}, 'id': {'type': 'integer'}}}},
    ],
    'memory': [
        {'name': 'memory', 'description': 'Change your notes, which every future chat is given '
         '(what belongs there: "Your memory" in your instructions). target "people" = anything '
         'about one person: who they are, their role, how they want to be reached or answered '
         '(by name; add their Slack id <@U…> when you know it, never wait for it); "memory" = '
         'the project, its tools and conventions. Make all changes to one target in '
         'ONE call with operations: the limit is checked on the result, so a full file takes a '
         'remove or merge together with the add.',
         'input_schema': {'type': 'object', 'properties': {
             'target': {'type': 'string', 'enum': ['memory', 'people']},
             'action': {'type': 'string', 'enum': ['add', 'patch', 'remove'],
                        'description': 'One change. Leave out when giving operations.'},
             'content': {'type': 'string', 'description': "add: the new entry. patch: the text "
                         "that replaces old_text; the rest of the entry stays."},
             'old_text': {'type': 'string', 'description': 'patch and remove: text from one entry. '
                          'patch replaces exactly this span; remove deletes the whole entry.'},
             'operations': {'type': 'array', 'description': 'Several changes, applied together.',
                            'items': {'type': 'object', 'properties': {
                                'action': {'type': 'string', 'enum': ['add', 'patch', 'remove']},
                                'content': _S, 'old_text': _S}}}},
             'required': ['target']}},
        {'name': 'skill', 'description': 'Write how to do a kind of task, for your future chats '
         '(see "Your memory" in your instructions). A skill is named, never addressed by a path: '
         'name it (lowercase letters, digits, hyphens). action write (text: the whole file; '
         'SKILL.md opens with front matter: name, and a description that says when to use it; '
         'then the steps, the commands that work, each pitfall with why), archive (a skill that '
         'no longer applies) or remove. file_path: a file inside the skill for long material '
         '(references/<file>), SKILL.md when left out.',
         'input_schema': {'type': 'object', 'properties': {
             'name': _S, 'action': {'type': 'string', 'enum': ['write', 'archive', 'remove']},
             'text': _S, 'file_path': _S}, 'required': ['name', 'action']}},
    ],
    'chats': [
        {'name': 'search_chats', 'description': 'Search your earlier chats (with anyone, and your '
         'scheduled runs) when someone refers to an earlier conversation or you need what was said '
         'before. query finds messages and answers holding all its words (else the most of them), one '
         'hit per chat; chat (an id from a result) reads that chat in order: with query it shows '
         'the part around the match, else its end, and before pages back from the end by that '
         'many characters.',
         'input_schema': {'type': 'object', 'properties': {
             'query': _S, 'chat': {'type': 'integer'}, 'before': {'type': 'integer'}}}},
    ],
    'github': [
        {'name': 'github', 'description': 'Call the GitHub REST API for one of your repositories. '
         'repo is its owner/name (leave it out when you have one). path is relative to it, e.g. "/pulls?state=open", "/pulls/12/files", '
         '"/issues/7/comments", "/commits?since=2026-10-01T00:00:00Z". GET reads; POST, PATCH, PUT '
         'and DELETE change things and ask the person first. Answers JSON, cut when long. For CI, '
         'read "/commits/<sha>/check-runs" (GitHub Actions): CI passed when every run is completed '
         'with conclusion success. Do not wait on "/commits/<sha>/status": it stays pending when the '
         'repository reports no commit statuses, as with Actions alone.',
         'input_schema': {'type': 'object', 'properties': {
             'method': {'type': 'string', 'enum': ['GET', 'POST', 'PATCH', 'PUT', 'DELETE']},
             'repo': _S, 'path': _S, 'body': {'type': 'object'}}, 'required': ['path']}},
    ],
}  # fmt: skip
# The project's sources, as chat asks them (`llm_core.sources.catalog`), plus the door for a tool
# that changes something, and chat's `query_database` for its databases. `ask_every`: the person
# answers each call of it (`gate.EVERY_TIME`).
_CATALOG = {t['name']: t for t in catalog.catalog_tools(None)}
GROUPS['sources'] = [
    *_CATALOG.values(),
    {**_CATALOG['source_call'], 'name': 'source_change', 'description': 'Run one tool of one '
     'source that changes something there (source_tools marks it "changes things"), with the '
     'same arguments as source_call. The person is asked first, every time: wait for their '
     'answer.', 'ask_every': 'changes something in a source'},
    chat_db.SPEC,  # a database: read-only SQL, its transaction always rolled back
]  # fmt: skip
SOURCE_TOOLS = tuple(t['name'] for t in GROUPS['sources'])
# The workspace's issue tracker and pull requests (`devtools/agents_issues.py`), each offered only
# when the workspace can: a tracker that creates issues, a GitHub that reaches the repo.
GROUPS['issues'] = [
    {
        'name': 'create_issue',
        'description': "Create a ticket in the workspace's ticket tracker. "
        'Answers its key and link. Never searches, never changes a ticket.',
        'input_schema': {
            'type': 'object',
            'properties': {'title': _S, 'body': _S},
            'required': ['title'],
        },
    },
]
GROUPS['pull_requests'] = [
    {
        'name': 'open_pull_request',
        'description': 'Push the commits in your folder (HEAD; commit '
        'first, never with --no-verify and never by faking or stubbing a tool a hook needs: when '
        'a git hook rejects a commit, fix what it reports and commit again; if it cannot pass, '
        'say so) and open a pull request, named the way this workspace names them. issue: the ticket '
        'key it implements (like PROJ-123), if any.',
        'input_schema': {
            'type': 'object',
            'properties': {'title': _S, 'body': _S, 'issue': _S, 'repo': _S, 'base': _S},
            'required': ['title'],
        },
    },
]
# A pull request that is already open (`devtools/agents_pr_branch.py`): its branch brought into the
# agent's folder, and the agent's commits pushed to it, by the worker (`host_agent/agent_pr.py`).
_PR = {'pull_request': {**_S, 'description': 'Its number, or its link on github.com.'}, 'repo': _S}
GROUPS['pull_request_branch'] = [
    {
        'name': 'fetch_pull_request',
        'description': "Bring an open pull request's branch into your folder, as "
        'origin/<branch>, and learn its name. Use it instead of git fetch or git pull, which may '
        'have no GitHub login here. It changes none of your files: check the branch out '
        'afterwards with the git command it answers.',
        'input_schema': {'type': 'object', 'properties': _PR, 'required': ['pull_request']},
    },
    {
        'name': 'push_to_pull_request',
        'description': 'Push the commits in your folder (HEAD; commit first) to an open pull '
        "request's own branch. Use it instead of git push. Never forced: when the branch moved, "
        'fetch_pull_request, rebase onto it and call this again. The person is asked first. '
        'Answers the commit it pushed.',
        'input_schema': {'type': 'object', 'properties': _PR, 'required': ['pull_request']},
    },
]
# A Chrome extension build's outcome per mark (`devtools/extension/agent.py`): offered only to the
# turn that runs a build.
GROUPS['build_report'] = [
    {
        'name': 'report_results',
        'description': 'Report what you did with every mark of the Chrome extension build you '
        'were given, once, after your last change. Each mark key from the message, with outcome '
        'placed (a commit of yours carries the change; give its sha as commit) or '
        'could_not_place (give the reason), or noted for a mark that is a note only. An answer '
        'that names a problem: fix it and call again.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'results': {
                    'type': 'array',
                    'items': {
                        'type': 'object',
                        'properties': {
                            'key': _S,
                            'outcome': {
                                'type': 'string',
                                'enum': ['placed', 'could_not_place', 'noted'],
                            },
                            'reason': _S,
                            'commit': _S,
                        },
                        'required': ['key', 'outcome'],
                    },
                }
            },
            'required': ['results'],
        },
    },
]
# Search the web and read public pages, run by Varic (`llm_core.web`), never the harness's own.
GROUPS['web'] = list(llm_web.SPECS)
_DECLARED = {t['name']: t for group in GROUPS.values() for t in group}
gate.EVERY_TIME.update({n: t['ask_every'] for n, t in _DECLARED.items() if t.get('ask_every')})


def read_input(tool, given):
    """`(input, '')` as a Varic tool's declaration reads it, or `(given, why not)`. Read ONCE,
    where the call enters (`proxy`), so the gate judges and Varic runs the same value: an
    `object` argument a model sent as JSON text is read here."""
    name = rules.varic_name(tool)
    spec = _DECLARED.get(name)
    if spec is None or not isinstance(given, dict):
        return given, ''
    out = dict(given)
    for key, declared in spec['input_schema'].get('properties', {}).items():
        value = out.get(key)
        if declared.get('type') != 'object' or value is None:
            continue
        if isinstance(value, str):
            try:
                value = json.loads(value or '{}')
            except ValueError:
                pass
        if isinstance(value, dict):
            out[key] = value
        elif name in SOURCE_TOOLS:  # another tool (github's `body`) keeps what it was sent
            return given, f'{key} must be an object (a JSON object).'
    return out, ''


def names(groups) -> list:
    return [t['name'] for g in groups for t in GROUPS.get(g, ())]


def write_tools(home, groups) -> None:
    """A group this box does not know (a newer server's) is offered as nothing, not a crash."""
    tools = [t for g in groups for t in GROUPS.get(g, ())]
    Path(home, 'varic-tools.json').write_text(json.dumps(tools))


def _on_tools(token, body):
    """Runs a call the gate allowed. A harness's hook may have asked already; a call that skipped
    it (codex calls MCP tools from its code runner, or a shell reaches this URL) asks here, so no
    write runs unasked. A wait for the person answers {wait: id}, and the caller asks again with
    it, as the hook does: no request stays open longer than the gate's poll."""
    handler, found = HANDLERS.get(token), gate.GATES.get(token)
    if handler is None or found is None:
        return {'error': 'This turn has ended.'}
    tool, given = body.get('tool', ''), body.get('input') or {}
    key = gate.call_key(tool, given)
    if key not in found.cleared:
        verdict = found.ask(
            {'id': body['wait']} if body.get('wait') else {'tool': tool, 'input': given}
        )
        if verdict['decision'] == 'wait':
            return {'wait': verdict['id']}
        if verdict['decision'] != 'allow':
            return {'error': verdict.get('reason') or 'Not allowed.'}
    found.cleared.discard(key)
    try:
        result = handler(tool, given)
        return result if isinstance(result, dict) else {'text': result}
    except Exception as exc:
        return {'error': str(exc)[:500]}


proxy.on_tools = _on_tools
proxy.read_input = read_input
