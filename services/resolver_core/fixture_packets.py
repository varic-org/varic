"""Packet fixtures shared by both test tiers. Raw JSON-shaped dicts, as the wire carries
them — never pre-built dataclasses, so every test exercises the defensive parser too."""


def target(target_id='t_7', **over) -> dict:
    body = {
        'target_id': target_id,
        'selectors': {'css': 'main > section:nth-of-type(2) > div.plan-card:nth-child(3)'},
        'identity': {'tag': 'div', 'id': '', 'classes': ['plan-card'], 'attributes': {}},
        'text': {'own': '', 'full': '', 'normalized': '', 'truncated': False},
        'geometry': {'rect': {'x': 1, 'y': 2, 'w': 3, 'h': 4}, 'in_viewport': True},
        'computed': {'padding': '28px 22px'},
        'matched_rules': [],
        'ancestors': [{'tag': 'section', 'classes': ['plans'], 'data': {}}],
        'siblings': {'index': 2, 'count': 3, 'same_shape': True},
    }
    for key, value in over.items():
        if key in ('selectors', 'identity', 'text') and isinstance(value, dict):
            body[key] = {**body[key], **value}
        else:
            body[key] = value
    return body


def entry(entry_id='e_1', mode='element', **over) -> dict:
    body = {
        'entry_id': entry_id,
        'mode': mode,
        'created_at': '2026-08-21T09:14:31.002Z',
        'note': '',
        'targets': ['t_7'],
        'intent': {'kind': 'text', 'from': 'Team', 'to': 'Team plan'},
    }
    body.update(over)
    return body


def packet(entries=None, targets=None, **over) -> dict:
    body = {
        'v': 1,
        'schema': {'envelope': 1, 'client': '0.1.0'},
        'capabilities': ['crops'],
        'build_id': 'b_001',
        'created_at': '2026-08-21T09:20:00.000Z',
        'idempotency_key': 'b_001',
        'site': {
            'origin': 'https://app.customer.com',
            'branch': 'main',
            'branch_source': 'default',
        },
        'page': {
            'url': 'https://app.customer.com/pricing',
            'path': '/pricing',
            'query': {},
            'title': 'Pricing',
            'referrer': '',
            'lang': 'en',
        },
        'environment': {'dpr': 2, 'zoom': 1, 'units': 'css-px'},
        'build_hints': [],
        'assets': [],
        'targets': {t['target_id']: t for t in (targets or [target()])},
        'entries': entries or [entry()],
    }
    body.update(over)
    return body
