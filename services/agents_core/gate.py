import json
import secrets
import shlex
import threading

from . import internals, posts, proxy, remote, rules

GATES = {}
POLL_S = 240  # a long wait answers `wait` before a harness's HTTP client gives up
AUTO_FLOOR = 0.8
CARD = 1000


cut = rules.cut
ALWAYS_ASKS = {r['pattern'] for r in rules.ALWAYS if r['action'] == 'ask'}
#: Varic tools a person answers on EVERY call, by name -> why (`varic_tools` fills it from the
#: tools' own `ask_every`): no rule, "always", allow-all or decision model answers them.
EVERY_TIME = {}
TOO_LONG = ('This call is too long to show the person whole ({n} characters, at most {most}): '
            'do it in smaller steps.')  # fmt: skip


class Gate:
    def __init__(self, rules_, step):
        self.token = secrets.token_urlsafe(32)
        self.rules, self.step = rules_ or [], step
        self.pending = {}
        self.folder = None
        self.reads = []
        self.near = None
        self.walls = None  # internals.Walls: what no rule, allow-all or answer ever opens
        self.auto = None
        self.allow_all = False
        self.each = False  # ask before every edit and every command that does more than look
        self.secrets = [self.token]
        self.cleared = set()
        GATES[self.token] = self

    def redact(self, text):
        for s in self.secrets:
            text = text.replace(s, '[redacted]')
        return text

    def _leaves(self, words):
        given = {'command': shlex.join(words)}
        return rules.outside('bash', given, self.folder, self.reads, self.near)

    def always(self, aid, decision):
        p = self.pending.get(aid)
        return rules.from_card(p['card'], decision) if p else []

    def ask(self, body):
        """The harness's question -> {'decision': 'allow' | 'deny' | 'wait', 'reason', 'id'}."""
        p = self.pending.get(body.get('id')) or body
        verdict = self._ask(body)
        if verdict['decision'] == 'allow':
            self.cleared.add(call_key(p.get('tool', ''), p.get('input')))
        return verdict

    def _ask(self, body):
        aid = body.get('id')
        if not aid:
            tool, given = body.get('tool', ''), body.get('input')
            if self.walls and self.walls.deny(tool, given):
                return {'decision': 'deny', 'reason': internals.KEPT}
            action, why, pattern = rules.decide(self.rules, tool, given)
            every = EVERY_TIME.get(rules.varic_name(tool))
            if action == 'allow' and every:
                action, why = 'ask', every
            card = {}
            if body.get('event') == 'PermissionRequest' and action != 'block':
                # codex wants more than its sandbox gives (or flags the command itself): its
                # ask cannot be told from a sandbox escape, so only the person can say yes, and
                # each time (an "always" rule could not answer the next one).
                action, why = 'ask', 'codex asks for more access than its sandbox'
                said = given.get('description') if isinstance(given, dict) else None
                card = {'once': True}
                if isinstance(said, str):
                    card['detail'] = self.redact(cut(said, 500))
            elif (
                action == 'allow'
                and self.folder
                and (
                    rules.outside(tool, given, self.folder, self.reads, self.near)
                    or rules.changes_server(tool, given)
                )
            ):
                kind, shown = rules.subject(tool, given)
                if kind != 'shell':
                    action, why, card = 'ask', 'outside the working folder', {'once': True}
                elif not rules.exact(self.rules, shown):
                    why, kinds = rules.beyond(self.rules, given, self._leaves)
                    if tool == 'powershell':  # not this shell's quoting: only the exact command
                        why, kinds = remote.OUTSIDE, []
                    if why:
                        action, card = 'ask', ({'kinds': kinds} if kinds else {})
            if action == 'allow' and self.each and not self.allow_all and not every:
                asked, kinds = rules.asks(self.rules, tool, given)
                if asked:
                    action, why, card = 'ask', asked, ({'kinds': kinds} if kinds else {})
            if action == 'allow':
                return {'decision': 'allow'}
            if pattern in ALWAYS_ASKS or every or rules.changes_server(tool, given):
                card['once'] = True
            if to := posts.kinds(rules.varic_name(tool), given):
                # Beside the person's own Ask rule, which stays ahead of any channel, no "always".
                card.update({'kinds': to} if why == posts.WHY else {'once': True})
            text = self.redact(rules.subject(tool, given)[1])
            if every and action == 'ask' and len(text) > rules.LONGEST:
                return {
                    'decision': 'deny',
                    'reason': TOO_LONG.format(n=len(text), most=rules.LONGEST),
                }
            if action == 'block':
                self.step('status', 'blocked', {'message': f'Blocked by a rule: {cut(text, 200)}'})
                return {
                    'decision': 'deny',
                    'reason': f'Blocked by a rule ({pattern}). Do not retry it.',
                }
            if self.allow_all and not every:
                self.step(
                    'status', 'allowed', {'message': f'Allowed (allow all): {cut(text, 200)}'}
                )
                return {'decision': 'allow'}
            if self.auto and not card.get('once'):
                try:
                    sure = float(self.auto(tool, text))
                except Exception as exc:
                    sure, why = 0.0, f'{why}; the decision model did not answer ({str(exc)[:80]})'
                else:
                    why = f'{why}; the decision model was not sure ({sure:.2f})'
                if sure >= AUTO_FLOOR:
                    self.step('status', 'auto-approved', {'message': f'Allowed by the decision model '
                              f'({sure:.2f}): {cut(text, 200)}'})  # fmt: skip
                    return {'decision': 'allow'}
            aid = secrets.token_hex(8)
            card = {'id': aid, 'text': cut(text, CARD), 'why': why, **card}
            if len(text) > CARD:
                card['full'] = cut(text, rules.LONGEST)
            if len(text) > rules.LONGEST:
                card['once'] = True
            self.step('approval', tool, dict(card))
            self.pending[aid] = {
                'tool': tool,
                'input': given,
                'card': card,
                'event': threading.Event(),
                'decision': None,
            }
        p = self.pending.get(aid)
        if not p:
            return {'decision': 'deny', 'reason': 'That approval is gone.'}
        if not p['event'].wait(POLL_S):
            return {'decision': 'wait', 'id': aid}
        self.pending.pop(aid, None)
        if p['decision'] == 'allow':
            return {'decision': 'allow'}
        return {
            'decision': 'deny',
            'reason': p.get('reason') or 'The person said no. Do not retry it.',
        }

    def resolve(self, aid, decision, always=False, reason=''):
        p = self.pending.get(aid)
        if not p or p['decision'] is not None:
            raise ValueError('That approval has already been answered.')
        if decision not in ('allow', 'deny'):
            raise ValueError('Answer allow or deny.')
        always = bool(always and self.always(aid, decision))
        p.update(decision=decision, reason=reason)
        self.step('approval_result', p['tool'], {'id': aid, 'decision': decision, 'always': always})
        p['event'].set()

    def waiting(self):
        return any(p['decision'] is None for p in self.pending.values())

    def close(self):
        GATES.pop(self.token, None)
        for aid, p in list(self.pending.items()):
            if p['decision'] is None:
                self.resolve(aid, 'deny', reason='The turn ended before an answer.')


def call_key(tool, given):
    """One Varic tool call, whatever the harness calls the tool (mcp__varic__github, github)."""
    return rules.varic_name(tool), json.dumps(given or {}, sort_keys=True)


def find(aid):
    return next((g for g in list(GATES.values()) if aid in g.pending), None)


def _on_gate(token, body):
    found = GATES.get(token)
    return found.ask(body) if found else {'decision': 'deny', 'reason': 'This turn has ended.'}


proxy.on_gate = _on_gate
