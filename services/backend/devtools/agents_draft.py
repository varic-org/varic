"""Create via AI (R869): one chat turn that asks what it must and proposes an agent setup the
form applies. Nothing is saved here; every proposed value is checked by the validators a save
runs, and what fails is dropped with a sentence instead of failing the turn."""

from __future__ import annotations

import re

from agents_core import rules as agent_rules
from integrations.tracker import trackers

from . import agents, agents_sources, agents_triggers, chat_channels, execution, utility_llm
from .agents_draft_context import TRIGGER_KINDS, Live, live
from .agents_draft_parse import parse, picks
from .agents_draft_prompt import NEED_KINDS, conversation, system
from .agents_draft_words import refused, unusable
from .agents_templates import CHAT
from .chat_channels import ANY

SURFACE = 'agent_draft'
MAX_TOKENS = 4096
MOST_NEEDS = 6
#: The longest reply kept and sent back on later turns: far over what MAX_TOKENS of text comes to.
MOST_REPLY = 64_000
UNREADABLE = "The AI's {} came back broken. Ask it to try again."
UNCLEAR = 'it could not be read'
FLAGS = ('network', 'sandbox', 'worktree')
CHOICES = {'approvals': agents.APPROVALS, 'effort': agents.EFFORTS}

#: "Read files" on the form: an agent that cannot open its working folder cannot do much.
READ_FILES = ('read', 'ls', 'find')
#: What each setting must be, as JSON; one of another shape is left as the form has it.
SHAPES = {'name': str, 'summary': str, 'instructions': str, 'tools': list, 'network': bool,
          'sandbox': bool, 'worktree': bool, 'approvals': str, 'effort': str, 'model': str,
          'rules': list, 'unblock': list, 'repos': list, 'sources': dict, 'posts_to': list,
          'triggers': list}  # fmt: skip


def _live(project, agent, model: str, form: dict, actor) -> Live:
    ctx = (
        execution.of_project(project)
        if project is not None
        else execution.of_workspace(agent.workspace, agent.box)
    )
    return live(ctx, form, model, actor)


def turn(agent, project, model: str, messages: list[dict], form: dict, *, actor) -> dict:
    """The assistant's next message for the conversation `messages` about `agent`, to run on
    `project` (or on none): its prose, any questions, any draft, and what is missing."""
    model = model or utility_llm.model_at(project, 'mid', '', agent.workspace)
    ask = utility_llm.asker(project, model, SURFACE, agent.workspace)
    lv = _live(project, agent, model, form, actor)
    theirs = [m['text'] for m in messages if m['role'] == 'user']
    said = [p for text in theirs for p in picks(text).values()]
    lv.said = '\n'.join(theirs)
    lv.picked = dict(p['channel'] for p in said if 'channel' in p)
    result = ask(system(lv, form), conversation(messages, lv.known_repos()), MAX_TOKENS)
    return read((result.text or '')[:MOST_REPLY], agent, project, lv, form) | {
        'model': result.model or model
    }


def recheck(agent, project, model: str, form: dict, needs: list[dict], *, actor) -> dict:
    """Which of a reply's `needs` are still missing, and what is connected now. Asks no model."""
    model = model or utility_llm.model_at(project, 'mid', '', agent.workspace)
    lv = _live(project, agent, model, form, actor)
    return {'needs': _needs(needs, [], lv), 'connected': lv.connected()}


def read(raw: str, agent, project, lv: Live, form: dict) -> dict:
    """The reply as the panel shows it. Never raises on what the model wrote."""
    reply = parse(raw, lv.known_repos())
    problems = [UNREADABLE.format(reply.broken)] if reply.broken else []
    draft, needs = None, []
    if reply.setup is not None:
        draft, implied = check(reply.setup.get('draft'), agent, project, lv, form, problems)
        needs = _needs(reply.setup.get('needs'), implied, lv)
    return {'text': reply.prose, 'raw': raw, 'questions': reply.questions, 'draft': draft,
            'needs': needs, 'connected': lv.connected(), 'problems': list(dict.fromkeys(problems))}  # fmt: skip


def _said(items, what: str, problems) -> list:
    """The texts in a list the model wrote, and a sentence when it held anything else."""
    if any(not isinstance(i, str) for i in items):
        problems.append(f'Skipped {what} that could not be read.')
    return list(dict.fromkeys(i for i in items if isinstance(i, str)))


def _drop(problems, label, why) -> None:
    problems.append(f'{label} left as it is: {why}'.rstrip('.') + '.')


def _field(out, problems, key, value, label) -> None:
    """`value` into `out[key]` when a save would accept it."""
    try:
        out[key] = agents.validate({key: value}, partial=True)[key]
    except ValueError as exc:
        _drop(problems, label, str(exc))


def check(d, agent, project, lv: Live, form: dict, problems: list[str]):
    """(the draft's valid values, the needs it implies). A setting it left out is absent."""
    if not isinstance(d, dict):
        problems.append(UNREADABLE.format('setup'))
        return None, []
    out: dict = {}
    needs: list[str] = []
    wrong = [k for k, v in d.items() if v is not None and not isinstance(v, SHAPES.get(k, object))]
    for key in (k for k in wrong if k != 'unblock'):  # not a setting the form shows
        _drop(problems, key.capitalize(), UNCLEAR)
    d = {k: v for k, v in d.items() if v is not None and k not in wrong}
    if 'name' in d:
        name = d['name'].strip()
        try:
            agents.validate({'name': name}, partial=True)
            agents._unique_name(agent.workspace, name, agent.pk)
            out['name'] = name
        except ValueError as exc:
            _drop(problems, 'Name', str(exc))
    if 'summary' in d:
        out['summary'] = d['summary'].strip()[:300]
    if 'instructions' in d:
        _field(out, problems, 'instructions', d['instructions'], 'Instructions')
    if 'tools' in d:
        tools = _said(d['tools'], 'a tool', problems)
        unknown = [t[:80] for t in tools if t not in agents.TOOLS]
        if unknown:
            problems.append(f'Dropped tools Varic does not have: {", ".join(unknown)}.')
        kept = [t for t in tools if t in agents.TOOLS]
        _field(out, problems, 'tools', kept + [t for t in READ_FILES if t not in kept], 'Tools')
    for key in FLAGS:
        if key in d:
            _field(out, problems, key, d[key], key.capitalize())
    for key, allowed in CHOICES.items():
        if key in d:
            if d[key] in allowed:
                out[key] = d[key]
            else:
                _drop(
                    problems,
                    key.capitalize(),
                    f'"{d[key][:80]}" is not one of {", ".join(filter(None, allowed))}',
                )
    if lv.ai.model:
        out['model'], out['provider'] = lv.ai.model, lv.ai.provider
    elif 'model' in d and not lv.provider_gap:
        if d['model'] in ('', form.get('model', '')):
            out['model'] = d['model']
        else:
            _drop(problems, 'Model', 'pick models on the form')
    if 'rules' in d:
        _rules(out, d['rules'], d.get('unblock', []), agent, lv, problems)
    if 'repos' in d:
        _repos(out, d['repos'], lv, problems, needs)
    if 'sources' in d:
        _sources(out, d['sources'], agent, project, lv, problems)
    if 'posts_to' in d:
        _posts(out, d['posts_to'], lv, problems)
    if 'triggers' in d:
        out['triggers'] = _triggers(d['triggers'], agent, lv, problems, needs)
    return out, needs


def _rules(out, value, unblock, agent, lv: Live, problems) -> None:
    """The rules a save would accept, all or none: one read wrong could open what the rest close.
    The person's Block rules stay, ahead of what is new, but one they asked in the chat to drop."""
    try:
        agent_rules.validate(value)
    except ValueError:
        bad = next((r.get('pattern') for r in value if _bad_rule(r) and isinstance(r, dict)), '')
        why = 'one does not say allow, ask or block' if any(map(_bad_rule, value)) else 'too many'
        shown = f' ({bad.strip()[:80]})' if isinstance(bad, str) and bad.strip() else ''
        _drop(problems, 'Rules', why + shown)
        return
    rules = [{'pattern': r['pattern'], 'action': r['action']} for r in value]
    had = [{'pattern': r['pattern'], 'action': r['action']} for r in agent.rules or []]
    blocks = [r for r in had if r['action'] == 'block']
    dropped = [r['pattern'] for r in blocks if r not in rules and r['pattern'] in unblock
               and _asked_about(r['pattern'], lv.said)]  # fmt: skip
    kept = [r for r in blocks if r['pattern'] not in dropped]
    for r in kept:
        if r not in rules:
            problems.append(f'Kept your Block rule for {r["pattern"][:80]}. To remove it, say so.')
    if kept:
        first = had[: max(had.index(r) for r in kept) + 1]
        first = [r for r in first if r in kept or r in rules]
        rules = [*first, *(r for r in rules if r not in first)]
    if len(rules) > agent_rules.MOST:
        _drop(problems, 'Rules', 'too many')
        return
    out['rules'] = rules
    if dropped:
        out['unblock'] = dropped


def _bad_rule(rule) -> bool:
    try:
        agent_rules.validate([rule])
    except ValueError:
        return True
    return False


def _asked_about(pattern: str, said: str) -> bool:
    """The person's own messages speak of this rule: the model's word alone never drops it."""
    words = re.findall(r'\w{2,}', pattern.lower())
    said = said.lower()
    return bool(re.search(r'\b(un)?block|\brules?\b', said)) or (
        bool(words) and all(w in said for w in words)
    )


def _repos(out, value, lv: Live, problems, needs) -> None:
    repos = _said(value, 'a repo', problems)
    if repos and not lv.have['github']:
        needs.append('github')
        _drop(problems, 'Repos', 'GitHub is not connected')
        return
    known = lv.known_repos()
    unknown = [r for r in repos if r not in known] if lv.repos is not None else []
    if unknown:
        problems.append(f'Dropped repos its GitHub does not reach: {", ".join(unknown)}.')
    _field(out, problems, 'repos', [r for r in repos if r not in unknown], 'Repos')


def _sources(out, value, agent, project, lv: Live, problems) -> None:
    usable = {s['id'] for s in lv.sources}
    databases = {s['id'] for s in lv.sources if s['database']}
    ids, change = value.get('ids'), value.get('change') or []
    if (
        not {'ids', 'change'} & value.keys()
        or not isinstance(ids, (list, type(None)))
        or not isinstance(change, list)
    ):
        _drop(problems, 'Sources', UNCLEAR)
        return
    # An id may come back as the number it looks like.
    plain = lambda i: str(i) if type(i) is int else i  # noqa: E731
    change = _said([plain(i) for i in change], 'a source', problems)
    ids = None if ids is None else _said([plain(i) for i in ids], 'a source', problems)
    asked = {*(ids or []), *change}
    if unknown := sorted(asked - usable):
        names = {s['id']: s['name'] for s in lv.unusable}
        said = ', '.join(names.get(i, i[:80]) for i in unknown)
        problems.append(f'Dropped sources that are not connected and usable: {said}.')
    ids = None if ids is None else [i for i in ids if i in usable]
    allowed = usable if ids is None else set(ids)
    sources = {'ids': ids, 'change': [i for i in change if i in allowed - databases]}
    if agent.project_id == getattr(project, 'pk', None):
        try:
            sources = agents_sources.validate(agent, sources, lv.actor)
        except ValueError as exc:
            _drop(problems, 'Sources', str(exc))
            return
    out['sources'] = sources


def _posts(out, value, lv: Live, problems) -> None:
    """The channels it posts in unasked: only ones the person picked, in the chat or on the form."""
    known, kept = {**lv.placed, **lv.picked}, []
    for channel in _said(value, 'a channel', problems):
        row = next((c for c in chat_channels.registry().values() if c.names_channel(channel)), None)
        if row is None or channel not in known:
            problems.append('Dropped a channel to post in that you did not pick.')
        else:
            kept.append({'app': row.id, 'id': channel, 'name': known[channel]})
    out['posts_to'] = kept
    lv.posting = {p['id'] for p in kept}


def _in_channel(config: dict, lv: Live) -> dict:
    """A chat trigger's config in a channel the person picked, in the chat or on the form. One the
    model wrote itself is left out; the only channel picked in the chat stands in for it,
    unless it was picked to post in."""
    rest = {k: v for k, v in config.items() if k not in ('channel_id', 'channel_name')}
    known, channel = {**lv.placed, **lv.picked}, config.get('channel_id')
    if not isinstance(channel, str) or channel not in known:
        heard = [c for c in lv.picked if c not in lv.posting]
        if len(heard) != 1:
            return rest
        channel = heard[0]
    return {**rest, 'channel_id': channel, 'channel_name': known[channel]}


def need_labels() -> dict[str, str]:
    """The needs Varic can tell are met, by kind; a chat app's from the registry."""
    return {'provider': 'An AI provider', 'github': 'GitHub', CHAT: chat_channels.names(),
            **{c.id: c.name for c in chat_channels.registry().values()}}  # fmt: skip


def _why(kind: str) -> str:
    if kind == 'github':
        return 'It works on GitHub repos.'
    return f'Its triggers listen in {need_labels()[kind]}.'


def _triggers(value, agent, lv: Live, problems, needs) -> list:
    kept = []
    for t in value:
        kind = t.get('kind') if isinstance(t, dict) else None
        config = t.get('config', {}) if isinstance(t, dict) else None
        if kind not in TRIGGER_KINDS or not isinstance(config, dict):
            problems.append(unusable(t))
            continue
        # A run's own approvals would be a setting nobody is shown.
        config = {k: v for k, v in config.items() if k != 'approvals'}
        if channel := chat_channels.for_trigger(kind, config):
            config = _in_channel(config, lv)
            channel = chat_channels.for_trigger(kind, config)
        if kind == 'watch' and not str(config.get('prompt') or '').strip():
            problems.append(refused(kind, config, ValueError('Say what to watch for.')))
            continue
        probe = {**config, 'channel_id': config.get('channel_id') or '-'} if channel else config
        try:
            agents_triggers.validate({'agent_id': agent.id, 'kind': kind, 'config': probe})
        except (ValueError, TypeError) as exc:
            problems.append(refused(kind, config, exc))
            continue
        need = channel and (channel.id if config.get('channel_id') not in (None, '', ANY) else CHAT)
        if need and not lv.have[need]:
            needs.append(need)
        kept.append({'kind': kind, 'config': config})
    return kept


def _met(kind: str, label: str, lv: Live) -> bool:
    """A need by that name is connected already: a source or a tracker goes by its own name, and a
    need naming no tracker is met by any."""
    if kind in need_labels():
        return lv.have[kind]
    said = lambda n: n and re.search(rf'\b{re.escape(n)}\b', label, re.IGNORECASE)
    if kind == 'tracker':
        # By its vendor: "GitHub" is GitHub Issues.
        named = [t.name for t in trackers().values() if said(t.name.split()[0])]
        return any(n in lv.trackers for n in named) if named else lv.any_tracker
    return any(said(n) for s in lv.sources for n in (s['name'], s['mark']))


def _needs(value, implied: list[str], lv: Live) -> list[dict]:
    """The model's needs that are really missing, then what the draft implies, one per kind
    for a connection Varic can tell."""
    out, seen = [], set()
    if lv.provider_gap:
        implied = ['provider', *implied]
    said = [n for n in value if isinstance(n, dict)] if isinstance(value, list) else []
    for n in said:
        kind = n.get('kind')
        if kind not in NEED_KINDS:
            continue
        label, why = (n[k].strip() if isinstance(n.get(k), str) else '' for k in ('label', 'why'))
        label = (label or need_labels().get(kind, ''))[:80]
        if kind not in implied and _met(kind, label, lv):
            continue
        key = kind if kind in need_labels() else (kind, label.lower())
        if label and key not in seen:
            seen.add(key)
            out.append({'kind': kind, 'label': label, 'why': why[:200]})
    for kind in implied:
        if kind not in seen:
            seen.add(kind)
            why = lv.provider_gap if kind == 'provider' else _why(kind)
            out.append({'kind': kind, 'label': need_labels()[kind], 'why': why})
    return out[:MOST_NEEDS]
