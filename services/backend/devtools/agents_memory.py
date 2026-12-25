import re
import secrets
from datetime import timedelta
from typing import NamedTuple, TypedDict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from agents_core import memory

from . import agents_review, agents_seen, hidden_words
from .models import Agent

PATH = re.compile(r'^(MEMORY\.md|PEOPLE\.md|(skills|archive)/\w[\w.-]*(/\w[\w.-]*)+)$')
MAX_TEXT = memory.MAX_FILE
MAX_PENDING = 20
TIDY_EVERY = timedelta(days=7)
TIDY_FROM = 3
FRONT = re.compile(r'^---\s*\n(.*?)\n---', re.S)
TARGETS = {'memory': 'MEMORY.md', 'people': 'PEOPLE.md'}
ACTIONS = ('add', 'patch', 'remove')
SKILL_NAME = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
FOLD = str.maketrans(
    {'‘': "'", '’': "'", '“': '"', '”': '"', '–': '-', '—': '-', '`': None, '*': None}
)
DONE = 'It is in your memory folder from your next turn. This change is done; do not repeat it.'
WAITS = (
    'Nothing changed yet: it waits for a person to approve it in the Memory view; do not ask again.'
)


class Op(NamedTuple):
    action: str
    old: str
    text: str


class PendingChange(TypedDict):
    id: int
    at: str
    tool: str
    args: dict
    what: str
    new_text: str


LEARN = (
    'Learn this so you can do it in your future chats: {what}\n\n'
    'Gather what you need with your tools (read the folder, the page or the chat it names), then '
    'write it as a skill with the skill tool: a name (lowercase, hyphens) and its SKILL.md with '
    'front matter (name, and a description that says when to use it), the steps in order, the '
    'commands that work, and each pitfall with one clause of why. Keep SKILL.md short; long '
    'material goes in a file beside it (file_path references/<file>). If a skill already covers '
    'it, improve that one. Then say what you saved.'
)
TIDY = (
    'Tidy your memory with the memory and skill tools. Read your skills (skills/ in your memory '
    'folder): merge skills that cover the same kind of task, fix steps that contradict each '
    'other, archive a skill that no longer applies (never remove one), and leave one whose front '
    'matter says pinned: true as it is. In MEMORY.md and PEOPLE.md merge repeated entries and '
    'drop ones that are no longer true. Answer with what you changed, or "Nothing to tidy."'
)


def view(agent: Agent) -> dict:
    from .agents_memory_use import skill_uses

    files = agent.memory or {}
    uses, skills = skill_uses(agent), []
    for path, text in sorted(files.items()):
        parts = path.split('/')
        if len(parts) == 3 and parts[0] in ('skills', 'archive') and parts[2] == 'SKILL.md':
            head = _front(text)
            name, folder = head.get('name') or parts[1], f'{parts[0]}/{parts[1]}/'
            size = sum(len(t.encode()) for p, t in files.items() if p.startswith(folder))
            used = len(uses.get(parts[1], set()) | uses.get(name, set()))
            skills.append({'name': name, 'folder': parts[1], 'used': used, 'size': size,
                           'description': head.get('description', ''), 'archived': parts[0] == 'archive',
                           'pinned': head.get('pinned', '').lower() == 'true', 'path': path, 'text': text})  # fmt: skip
    pending = [
        {k: i[k] for k in ('id', 'at', 'what', 'new_text')} for i in agent.memory_pending or []
    ]
    return {'notes': files.get('MEMORY.md', ''), 'people': files.get('PEOPLE.md', ''),
            'limits': memory.LIMITS, 'skills': skills, 'tidied_at': agent.curated_at,
            'pending': pending}  # fmt: skip


def edit(agent: Agent, path: str, text) -> dict:
    """Write one file of Varic's copy (None removes it; a skill's SKILL.md removes the skill)."""
    _path(path)
    with transaction.atomic():
        files = dict(Agent.objects.select_for_update().get(pk=agent.pk).memory or {})
        if text is None or (path in memory.LIMITS and not str(text).strip()):
            files = _without(files, path)
        else:
            empty = path in memory.LIMITS and not str(files.get(path) or '').strip()
            files[path] = memory.as_entries(_sized(text)) if empty else _sized(text)
        Agent.objects.filter(pk=agent.pk).update(memory=files)
    agent.memory = files
    return view(agent)


def tool(turn, name, args) -> str:
    """The agent's call, checked in full against a copy of the memory, then made, or (from a
    review) held whole for a person when it is more than adds and a new skill."""
    if name == 'remember' or (name == 'memory' and 'file' in args and 'target' not in args):
        name, args = _from_remember(args)
    if closed := agents_seen.closed_to_all(turn):
        raise ValueError(hidden_words.not_saved(closed))
    review = turn.source == agents_review.SOURCE
    if review and name == 'skill' and args.get('action') == 'remove':
        raise ValueError('A review does not remove skills: archive a stale one.')
    with transaction.atomic():
        row = Agent.objects.select_for_update().get(pk=turn.agent_id)
        files = dict(row.memory or {})
        if name == 'skill':
            args = _skill_args(args, files)
        new, said = APPLY[name](files, args)
        reason = _hold_reason(name, args, files, new, review)
        if reason is None:
            Agent.objects.filter(pk=row.pk).update(memory=new)
            return f'{said} {DONE}'
        change = _pending(name, args, f'{reason}If approved: {said}', new)
        waiting = [i for i in row.memory_pending or [] if (i['tool'], i['args']) != (name, args)]
        if len(waiting) >= MAX_PENDING:
            raise ValueError(f'{MAX_PENDING} changes already wait for a person, so nothing was '
                             'changed. They settle them in the Memory view.')  # fmt: skip
        Agent.objects.filter(pk=row.pk).update(memory_pending=[*waiting, change])
    return f'Held: {change["what"]} {WAITS}'


def settle(agent: Agent, pid, approve: bool) -> dict:
    """Approve or reject a held change in one transaction. An approved one that no longer applies
    is dropped, and the person is told why."""
    error = None
    with transaction.atomic():
        row = Agent.objects.select_for_update().get(pk=agent.pk)
        waiting = list(row.memory_pending or [])
        item = next((i for i in waiting if i['id'] == pid), None)
        if item is None:
            raise ValueError('That change is no longer waiting.')
        files = dict(row.memory or {})
        if approve:
            try:
                files, _ = APPLY[item['tool']](files, item['args'])
            except ValueError as exc:
                error = f'Dropped: it no longer applies to the memory: {exc}'
        rest = [i for i in waiting if i is not item]
        Agent.objects.filter(pk=row.pk).update(memory=files, memory_pending=rest)
    if error:
        raise ValueError(error)
    agent.refresh_from_db()
    return view(agent)


def _inside(rel, name) -> str:
    """`file_path` as a path inside the skill's folder. A model that gives the whole path (the
    mount, skills/, the skill's own folder) gets it stripped; one that would nest another skill
    or a second SKILL.md is refused, because no CLI would ever load it."""
    rel = rel.replace('\\', '/').lstrip('/')
    for prefix in (memory.MEM.lstrip('/') + '/', 'skills/', f'{name}/'):
        rel = rel.removeprefix(prefix)
    if 'skills/' in f'/{rel}' or (rel.endswith('SKILL.md') and rel != 'SKILL.md'):
        raise ValueError(f'file_path is a file inside the skill {name}: SKILL.md, or one beside '
                         'it such as references/notes.md.')  # fmt: skip
    return rel


def _skill_args(args, files) -> dict:
    """A skill call as {action, path, text}. It names the skill (`name`, and `file_path` inside its
    folder, SKILL.md by default), and Varic builds the path. An older call gives `path`; one
    written from where a CLI mounts the skills (skills/agent/<name>/…) lands on <name>."""
    if args.get('name') is not None:
        name, rel = str(args['name']).strip(), str(args.get('file_path') or 'SKILL.md').strip()
        if not SKILL_NAME.fullmatch(name):
            raise ValueError("name is the skill's name: lowercase letters, digits and hyphens.")
        path = f'skills/{name}/{_inside(rel, name)}'
    else:
        path = str(args.get('path') or '').strip()
        folded = 'skills/' + path[len('skills/agent/') :]
        if path.startswith('skills/agent/') and (
            folded.endswith('/SKILL.md')
            or any(k.startswith(_skill_folder(folded) + '/') for k in files)
        ):
            path = folded
    return {'action': args.get('action'), 'path': path, 'text': args.get('text')}


def _new_hosts(files, new) -> set[str]:
    known = {h for text in files.values() for h in memory.hosts(text)}
    return {h for p, t in new.items() if t != files.get(p) for h in memory.hosts(t)} - known


def _hold_reason(name, args, files, new, review) -> str | None:
    if outside := _new_hosts(files, new):
        return f'It names {", ".join(sorted(outside))}, so a person approves it first. '
    path = str(args.get('path') or '')
    if name == 'skill' and (why := memory.threat_reason(new.get(path))):
        return f'It {why}, so a person reads it first. '
    if not review:
        return None
    if name == 'memory':
        return '' if any(op.action != 'add' for op in _ops(args)) else None
    return None if args.get('action') == 'write' and not _known_skill(path, files, new) else ''


def _known_skill(path, files, new) -> bool:
    folder = _skill_folder(path)
    names = {_front(t).get('name') for p, t in files.items() if p.endswith('/SKILL.md')}
    return any(k.startswith(folder + '/') for k in files) or (
        _front(new.get(path)).get('name') in names - {None}
    )


def _skill_folder(path) -> str:
    return '/'.join(path.split('/')[:2])


def _pending(name, args, said, new) -> PendingChange:
    path = TARGETS.get(args.get('target')) if name == 'memory' else str(args.get('path') or '')
    # Random, never a counter or a clock: a reused id lets a stale view settle another change,
    # and a clock repeats within one tick on Windows. 52 bits: a safe integer in the app.
    return {'id': secrets.randbits(52), 'at': timezone.now().isoformat(), 'tool': name,
            'args': args, 'what': said, 'new_text': new.get(path.strip(), '')}  # fmt: skip


def _from_remember(args) -> tuple[str, dict]:
    action, path = args.get('action'), str(args.get('file') or 'MEMORY.md').strip()
    text, old = args.get('text') or args.get('content'), args.get('old_text')
    if path.startswith(('skills/', 'archive/')):
        return 'skill', {'action': action, 'path': path, 'text': text}
    target = next((t for t, p in TARGETS.items() if p == path), None)
    if action == 'replace':
        ops = [{'action': 'remove', 'old_text': old}, {'action': 'add', 'content': text}]
        return 'memory', {'target': target, 'operations': ops}
    return 'memory', {'target': target, 'action': action, 'content': text, 'old_text': old}


def _ops(args) -> list[Op]:
    raw = args.get('operations') or [args]
    if not isinstance(raw, list) or not all(isinstance(op, dict) for op in raw):
        raise ValueError('operations is a list of {action, content, old_text}.')
    ops = [
        Op(o.get('action'), str(o.get('old_text') or '').strip(),
           str(o.get('content') or o.get('new_text') or '').strip())
        for o in raw
    ]  # fmt: skip
    for op in ops:
        if op.action not in ACTIONS:
            raise ValueError('action is add, patch or remove.')
        if op.action != 'remove' and not op.text:
            raise ValueError(f'{op.action} needs content.')
    return ops


def _notes(files, args) -> tuple[dict, str]:
    ops = _ops(args)
    path = TARGETS.get(args.get('target'))
    if path is None:
        raise ValueError('target is "memory" (your notes) or "people" (who someone is).')
    was = memory.ENTRY_SEPARATOR.join(memory.entries(files.get(path)))
    kept, said = memory.entries(was), []
    for op in ops:
        kept, message = _op(kept, op, path)
        said.append(message)
    new, limit = memory.ENTRY_SEPARATOR.join(kept), memory.LIMITS[path]
    size = memory.size(new)
    if size > limit and size > memory.size(was):
        raise ValueError(f'{path} would hold {size} of its {limit} characters, so nothing '
                         f'was changed. In ONE call, remove or merge entries to free '
                         f'{size - limit}, with the add. It holds:\n{was}')  # fmt: skip
    said.append(f'{path}: {size} of {limit} characters.')
    other = next(p for p in TARGETS.values() if p != path)
    if near := _alike(memory.entries(files.get(other)), ops):
        said.append(
            f'{other} also holds, perhaps the same fact (keep it in one place):\n' + '\n'.join(near)
        )
    return {**files, path: new}, ' '.join(said)


def _alike(entries, ops: list[Op]) -> list:
    words = lambda text: set(re.findall(r'\w{4,}', _fold(text)))
    about = set().union(*(words(f'{op.text} {op.old}') for op in ops))
    return [e for e in entries if len(words(e) & about) >= 2]


def _op(entries: list[str], op: Op, path) -> tuple[list[str], str]:
    if op.action == 'add':
        if op.text in entries:
            return entries, 'That entry was already there.'
        _refuse_threat(op.text)
        return [*entries, op.text], 'Added.'
    i = _find(entries, op.old, path)
    if op.action == 'remove':
        return [*entries[:i], *entries[i + 1 :]], f'Removed: {entries[i]}'
    if entries[i].count(op.old) != 1:
        raise ValueError(
            f'old_text must appear exactly once, as written, in the entry: {entries[i]}'
        )
    now = entries[i].replace(op.old, op.text)
    _refuse_threat(now)
    return [*entries[:i], now, *entries[i + 1 :]], f'Now: {now}'


def _refuse_threat(entry) -> None:
    if why := memory.threat_reason(entry):
        raise ValueError(f'Refused: that entry {why}; memory holds facts. Nothing was changed.')


def _find(kept, old, path) -> int:
    if not old:
        raise ValueError('Give old_text: text from the entry.')
    for same in (lambda e: e == old, lambda e: old in e, lambda e: _fold(old) in _fold(e)):
        hits = [i for i, e in enumerate(kept) if same(e)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f'old_text is in {len(hits)} entries of {path}: be more specific.')
    words = set(_fold(old).split())
    near = sorted(kept, key=lambda e: -len(words & set(_fold(e).split())))[:3]
    raise ValueError(
        f'No entry of {path} holds that old_text. Closest:\n' + '\n'.join(near or ['(empty)'])
    )


def _fold(text) -> str:
    return ' '.join(text.translate(FOLD).split()).lower()


def _skill(files, args) -> tuple[dict, str]:
    action, path = args.get('action'), str(args.get('path') or '').strip()
    text = str(args.get('text') or '').strip()
    _path(path)
    if not path.startswith('skills/'):
        raise ValueError('path is a skill file: skills/<name>/SKILL.md, or a file beside it.')
    skill = _skill_folder(path)
    if action == 'write':
        _clash(files, path)
        _sized(text or None)
        if path.endswith('/SKILL.md') and not {'name', 'description'} <= _front(text).keys():
            raise ValueError('SKILL.md must open with front matter: ---, name: <name>, '
                             'description: <when to use it>, ---. Without it no chat finds the skill.')  # fmt: skip
        return {**files, path: text}, f'Saved {path}.'
    if action == 'remove' and path.count('/') > 1 and not path.endswith('/SKILL.md'):
        if path not in files:
            raise ValueError(f'You have no file {path}.')
        return {k: v for k, v in files.items() if k != path}, f'Removed {path}.'
    if action in ('archive', 'remove'):
        moved = {k: v for k, v in files.items() if k.startswith(skill + '/')}
        if not moved:
            raise ValueError(f'You have no skill {skill}.')
        files = _without(files, skill + '/SKILL.md')
        if action == 'archive':
            files.update({'archive/' + k.split('/', 1)[1]: v for k, v in moved.items()})
        return files, f'{"Archived" if action == "archive" else "Removed"} {skill}.'
    raise ValueError('action is write, archive or remove.')


APPLY = {'memory': _notes, 'skill': _skill}
TOOLS = (*APPLY, 'remember')


def _path(path) -> None:
    if not isinstance(path, str) or not PATH.match(path) or '..' in path.split('/'):
        raise ValueError('That is not a file of the memory folder.')


def _clash(files, path) -> None:
    if any(k.startswith(path + '/') or path.startswith(k + '/') for k in files):
        raise ValueError(f'{path} clashes with a file or folder already in your memory.')


def _sized(text) -> str:
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > MAX_TEXT:
        raise ValueError(f'Give the text: a file holds at most {MAX_TEXT // 1024} KB.')
    return text


def _without(files, path) -> dict:
    skill = path.rsplit('/', 1)[0] + '/' if path.endswith('/SKILL.md') else None
    return {k: v for k, v in files.items() if not (k == path or skill and k.startswith(skill))}


def learn(agent: Agent, what: str, by=None):
    from . import agents_inbox

    if not isinstance(what, str) or not what.strip():
        raise ValueError('Say what it should learn.')
    return agents_inbox.post(agents_inbox.Source.APP, agent=agent, by=by,
                             text=LEARN.format(what=what.strip()), origin='Learn')  # fmt: skip


def tidy_due() -> int:
    """Agents with skills to tidy, idle, and not tidied this week: start each one's tidy."""
    from . import agents, agents_review

    since = timezone.now() - TIDY_EVERY
    due = Agent.objects.filter(project__deleted_at__isnull=True).filter(
        Q(curated_at__isnull=True) | Q(curated_at__lt=since)
    )
    started = 0
    for agent in due:
        skills = sum(
            1 for p in agent.memory or {} if p.startswith('skills/') and p.endswith('/SKILL.md')
        )
        if skills < TIDY_FROM:
            continue
        if agent.turns.filter(status__in=agents.ACTIVE).exists():
            continue
        Agent.objects.filter(pk=agent.pk).update(curated_at=timezone.now())
        agents_review.start(agent, TIDY, 'Skill tidy')
        started += 1
    return started


def _front(text) -> dict:
    found = FRONT.match(text or '')
    out = {}
    for line in (found[1] if found else '').splitlines():
        key, _, value = line.partition(':')
        if value:
            out[key.strip()] = value.strip().strip('"\'')
    return out
