"""Before a project's first setup run: "Is `<branch>` your main branch?", asked once.

Setup on a stale branch fails for reasons nobody can see (a repository whose default is
`master` was set up on a two-year-old `main`). So the branch is LEARNED first -- GitHub's
`default_branch`, or the folder's own -- and then shown to the person: Yes, or another branch
by name, checked against the repository's branch list. A default nobody could learn is never
guessed: the question then has no Yes, only the list and a typed name.

Asked again when nobody confirmed the stored branch, or when it is no longer on the remote.
The ask rides the setup thread (`setup_inbox.record_frames`), the same card as the run's own
questions; the answer comes back on `/setup/capture/` as `{"answer": {id, value}}`.

A folder on this computer is different: setup runs on whatever is checked out there, and
Varic never switches a person's working copy. So the question shows the checked-out branch,
warns when it is not the repository's default (`origin/HEAD`), and its only Yes is that
branch; another branch is checked out by the person, then Set up is pressed again. That yes
is the SETUP's confirmation (`run_detail['folder_branch']`), never the project's default
branch, which stays what the repository says (`origin/HEAD`).

A skip or a no names no branch: the question is asked again, never read as a branch name.

A plain module, no ninja: `gate` returns a response body to send, or the capture body to go on.
"""

from __future__ import annotations

import re

from django.conf import settings

from setup_core import transcript as tx

from . import branch_truth, local_box, repo_branches, setup_inbox

PREFIX = 'branch-'
#: How many other branches the card offers beside the Yes.
OFFERED = 6
_YES = re.compile(r'^\s*yes\b[^`]*`([^`]+)`', re.I)
_ANOTHER = re.compile(r'^\s*use another branch\s*:?\s*', re.I)
_NAME = re.compile(r'^[A-Za-z0-9._/-]+$')
#: An answer that picks nothing: the card's Skip, a no, an empty value.
_DECLINE = re.compile(r"^\s*(?:$|skip|no\b|none\b|not now|never ?mind|leave it|don['’]?t\b)", re.I)
FIRST = 'Setup starts once a branch is chosen.'


def declined(value) -> bool:
    return bool(_DECLINE.match(str(value or '')))


def ref_ok(name: str) -> bool:
    """`git check-ref-format --branch`, without git: what a branch may be called."""
    parts = name.split('/')
    return bool(
        _NAME.match(name)
        and not name.startswith(('-', '/'))
        and not name.endswith(('/', '.', '.lock'))
        and '..' not in name
        and '//' not in name
        and name != '@'
        and not any(p.startswith('.') or p.endswith('.lock') for p in parts)
    )


def _names(project) -> tuple[list, bool]:
    """`(branches, reached)`: `reached` True only when the list is the WHOLE repository's --
    False when it could not be asked for, or when GitHub's list stopped at its cap (a repo with
    more branches than `repo_branches.MAX_BRANCHES`), so a name missing from it proves nothing
    (2026-12-10: `master` of a 300+ branch repo was refused as "not a branch", in a loop)."""
    if local_box.runs_here(project):
        # Read from the folder in process, on the desktop profile only (`detect_default_branch`).
        if settings.BOX_RPC_TRANSPORT != 'inproc':
            return [], False
        names = local_box.branches(project)
        return names, bool(names)
    got = repo_branches.fetch(project)
    return list(got.names), got.reason is None and got.complete


def _default(project) -> str:
    """The branch the repository itself calls its default, or '' when nobody can say."""
    if project.branch_from in (branch_truth.USER, branch_truth.FOLDER):
        return project.default_branch
    if local_box.runs_here(project):
        name = local_box.detect_default_branch(project)
        if name:
            fields = {'default_branch': name, 'branch_from': branch_truth.FOLDER}
            type(project).objects.filter(pk=project.pk).update(**fields)
            project.default_branch, project.branch_from = name, branch_truth.FOLDER
        return name
    return branch_truth.learn(project)


def needed(project, names: list, reached: bool) -> bool:
    if project.branch_confirmed_at is None:
        return True
    return bool(reached and names and project.default_branch not in names)


def _history(project) -> list:
    return setup_inbox.transcript(setup_inbox._row(project))


def _open(history: list) -> dict | None:
    return next((a for a in tx.pending(history) if str(a.get('id', '')).startswith(PREFIX)), None)


def _ask(project, history: list, names: list, note: str = '') -> dict:
    n = sum(1 for e in history if e.get('kind') == 'ask' and e['ask']['id'].startswith(PREFIX))
    default = _default(project)
    where = project.github_repo or 'this folder'
    lead = f'{note} ' if note else ''
    if default:
        yes = f'Yes, use `{default}`'
        question = (
            f'{lead}Is `{default}` your main branch? Setup runs on it. To use another branch, '
            'type its name.'
        )
        options = [yes, *[b for b in names if b != default][:OFFERED]]
    else:
        yes = ''
        question = (
            f'{lead}Varic could not learn the default branch of {where}. Which branch is your '
            'main branch? Pick one or type its name.'
        )
        options = names[: OFFERED + 1]
    ask = {
        'id': f'{PREFIX}{n + 1}',
        'kind': 'question',
        'question': question,
        'options': options,
        'recommended': yes,
        'default': default,
    }
    setup_inbox.record_frames(project, [{'event': 'needs_you', 'ask': ask}], own=True)
    return ask


def parse(value) -> str:
    """The branch an answer names: the Yes option's, or a picked or typed name."""
    text = str(value or '').strip()
    m = _YES.match(text)
    if m:
        return m.group(1).strip()
    return _ANOTHER.sub('', text).strip().strip('`\'"').strip()


def _valid(project, name: str, names: list, reached: bool) -> bool:
    """A name git would take, and a branch of the repository: on the list when the list is
    whole; else GitHub's own default, or found by name in GitHub's branch search. A search
    that cannot be reached refutes nothing."""
    if not ref_ok(name):
        return False
    if reached and names:
        return name in names
    if name in names or not project.github_repo or local_box.runs_here(project):
        return True
    if project.branch_from == branch_truth.GITHUB and name == project.default_branch:
        return True
    found = repo_branches.fetch(project, query=name)
    return found.reason is not None or name in found.names


def _answer(project, history: list, ask: dict, value, names: list, reached: bool):
    """`(chosen, None)` when the answer names a branch, else `(None, the next ask)`."""
    name = parse(value)
    setup_inbox.record_frames(
        project, [{'event': 'answered', 'id': ask['id'], 'value': value}], own=True
    )
    history = _history(project)
    if declined(value):
        return None, _ask(project, history, names, FIRST)
    if not _valid(project, name, names, reached):
        where = project.github_repo or 'this folder'
        said = f'`{name}` is not a branch of {where}.' if ref_ok(name) else 'That names no branch.'
        return None, _ask(project, history, names, said)
    return name, None


def _here(project) -> dict:
    """What a folder on this computer has checked out (`local_box.folder_branch`), {} for a
    project that is not on this computer or a folder that cannot be asked."""
    return local_box.folder_branch(project) if local_box.runs_here(project) else {}


def _folder_confirmed(project):
    """The checked-out branch this setup was confirmed on ('' a detached HEAD), None if never."""
    row = setup_inbox._row(project)
    return ((row and row.run_detail) or {}).get('folder_branch')


def _folder_confirm(project, here: dict) -> None:
    """Their yes is the setup's; the project's default stays the repository's own."""
    row = setup_inbox._row(project)
    detail = {**(row.run_detail or {}), 'folder_branch': here['checked_out']}
    type(row).objects.filter(pk=row.pk).update(run_detail=detail)
    origin = here['origin']
    if origin and project.branch_from != branch_truth.USER:
        fields = {'default_branch': origin, 'branch_from': branch_truth.FOLDER}
        type(project).objects.filter(pk=project.pk).update(**fields)
        project.default_branch, project.branch_from = origin, branch_truth.FOLDER


def _folder_needed(project, here: dict) -> bool:
    # Never confirmed, or confirmed on another branch: the person has since switched it.
    return _folder_confirmed(project) != here['checked_out']


def _folder_ask(project, history: list, here: dict, note: str = '') -> dict:
    n = sum(1 for e in history if e.get('kind') == 'ask' and e['ask']['id'].startswith(PREFIX))
    out, origin = here['checked_out'], here['origin']
    lead = f'{note} ' if note else ''
    if out:
        yes = f'Yes, set up `{out}`'
        question = (
            f'{lead}Setup runs on `{out}`, the branch checked out in this folder. Varic never '
            'switches your branch.'
        )
        # A note already says how to set up another branch: not said twice.
        if origin and origin != out and 'check it out' not in note:
            question += (
                f" `{out}` is not the repository's default branch `{origin}`: to set up "
                f'`{origin}`, check it out in the folder and press Set up again.'
            )
    else:
        yes = 'Yes, set up the checked-out commit'
        question = (
            f'{lead}No branch is checked out in this folder (a detached HEAD). Setup runs on '
            'the commit checked out; Varic never switches it.'
        )
    ask = {
        'id': f'{PREFIX}{n + 1}',
        'kind': 'question',
        'question': question,
        'options': [yes],
        'recommended': yes,
        'default': out,
    }
    setup_inbox.record_frames(project, [{'event': 'needs_you', 'ask': ask}], own=True)
    return ask


def _folder_open(project, history: list, here: dict) -> dict:
    """The open question when it is still about what is checked out, else a fresh one."""
    ask = _open(history)
    if ask is not None and ask.get('default') == here['checked_out']:
        return ask
    if ask is not None:
        frame = {'event': 'ask_closed', 'id': ask['id'], 'why': 'the folder changed branch'}
        setup_inbox.record_frames(project, [frame], own=True)
        history = _history(project)
    return _folder_ask(project, history, here)


def _folder_answer(project, ask: dict, value, here: dict) -> dict | None:
    """None when the answer is a yes to what is checked out now, else the next ask."""
    setup_inbox.record_frames(
        project, [{'event': 'answered', 'id': ask['id'], 'value': value}], own=True
    )
    history = _history(project)
    out, name = here['checked_out'], parse(value)
    yes = str(value or '').strip().lower().startswith('yes')
    if declined(value):
        return _folder_ask(project, history, here, FIRST)
    if (out and name == out) or (not out and yes and ask.get('default') == ''):
        _folder_confirm(project, here)
        return None
    note = (
        f'`{name}` is not checked out in this folder, and Varic never switches it: check it out '
        'there and press Set up again.'
        if ref_ok(name) and not yes
        else 'That is not the branch checked out here.'
        if not yes
        else 'The folder has changed branch since you were asked.'
    )
    return _folder_ask(project, history, here, note)


def _folder_gate(project, body: dict, here: dict) -> tuple[dict | None, dict]:
    answer = body.get('answer') if isinstance(body.get('answer'), dict) else None
    ask_id = str((answer or {}).get('id') or '')
    history = _history(project)
    if ask_id.startswith(PREFIX):
        rest = {k: v for k, v in body.items() if k != 'answer'}
        ask = tx.ask_of(history, ask_id)
        if ask is None or ask_id not in {a['id'] for a in tx.pending(history)}:
            if not _folder_needed(project, here):
                return None, rest
            return {'asks': [_folder_open(project, history, here)]}, rest
        again = _folder_answer(project, ask, answer.get('value'), here)
        return ({'asks': [again]}, rest) if again is not None else (None, rest)
    if not _folder_needed(project, here):
        return None, body
    _queue_said(project, body)
    return {'asks': [_folder_open(project, history, here)]}, body


def _queue_said(project, body: dict) -> None:
    said = str(body.get('say') or '').strip()
    if said:
        text, secrets, kept = setup_inbox.lifted(project, said)
        setup_inbox._queue(project, {'text': text, 'echo': True, 'secrets': secrets, 'kept': kept})


def gate(project, body: dict) -> tuple[dict | None, dict]:
    """`(response, body)`: a response to send (the branch question, 202) and nothing starts;
    or None and the capture body to start the run with (a branch answer taken out)."""
    here = _here(project)
    if here:
        return _folder_gate(project, body, here)
    answer = body.get('answer') if isinstance(body.get('answer'), dict) else None
    ask_id = str((answer or {}).get('id') or '')
    history = _history(project)
    names, reached = _names(project)
    if ask_id.startswith(PREFIX):
        ask = tx.ask_of(history, ask_id)
        rest = {k: v for k, v in body.items() if k != 'answer'}
        if ask is None or ask_id not in {a['id'] for a in tx.pending(history)}:
            # Answered already (a second window, a double press): the open one, if any.
            if not needed(project, names, reached):
                return None, rest
            return {'asks': [_open(history) or _ask(project, history, names)]}, rest
        name, again = _answer(project, history, ask, answer.get('value'), names, reached)
        if again is not None:
            return {'asks': [again]}, rest
        learned = ask.get('default') == name and project.branch_from in (
            branch_truth.GITHUB,
            branch_truth.FOLDER,
        )
        branch_truth.choose(
            project, name, source=project.branch_from if learned else branch_truth.USER
        )
        return None, rest
    if not needed(project, names, reached):
        return None, body
    _queue_said(project, body)
    if project.branch_confirmed_at is not None:
        note = f'`{project.default_branch}` is not on the remote any more.'
        type(project).objects.filter(pk=project.pk).update(branch_confirmed_at=None)
        project.branch_confirmed_at = None
        return {'asks': [_ask(project, history, names, note)]}, body
    return {'asks': [_open(history) or _ask(project, history, names)]}, body
