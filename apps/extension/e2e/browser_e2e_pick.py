"""The merged Pick journey — click to change, Shift-click to measure — lifted out of
browser_e2e.py, which sits near the 500-line ceiling.

Measure stopped being a mode on 2026-10-13: a Shift-click in Pick sets or completes a
measurement between two elements. What this helper pins is what a designer would notice if it
broke: two Shift-clicks make ONE measure entry naming two elements; a Shift-click over unsaved
steps is refused and loses nothing; and a popover moves by its drag handle and only by it.

The overlay lives in a CLOSED shadow root, so its nodes are read through CDP
(`DOM.getDocument` with `pierce`), which is the debugger's view and not something page script
can do. Node ids from one document read are stale after the next, so every lookup re-reads.

Like `browser_e2e_devtools.py` it is a helper, not a suite: it needs the fixture site with Pick
armed and nothing chosen, and it leaves Pick armed with nothing chosen. It adds one measure
entry to the draft, which the caller's Build press then sends.
"""

import json

DIRTY_TOAST = 'Add or cancel this change first — measuring starts from the page as it is.'


def run(ctx, panel, site, sw, check):
    cdp = ctx.new_cdp_session(site)
    cdp.send('DOM.enable')

    def nodes():
        doc = cdp.send('DOM.getDocument', {'depth': -1, 'pierce': True})['root']
        found = []

        def walk(n, inside, layer):
            attrs = dict(
                zip(n.get('attributes', [])[::2], n.get('attributes', [])[1::2], strict=False)
            )
            rec = None
            if inside and n.get('nodeType') == 1:
                layer = attrs.get('data-layer', layer)
                rec = {
                    'id': n['nodeId'],
                    'attrs': attrs,
                    'layer': layer,
                    'cls': attrs.get('class', '').split(),
                }
                found.append(rec)
            text = n.get('nodeValue', '') if n.get('nodeType') == 3 else ''
            for child in n.get('children', []):
                text += walk(child, inside, layer)
            for root in n.get('shadowRoots', []):
                walk(root, inside or n['nodeName'].lower().startswith('varic-pointer'), layer)
            if rec is not None:
                rec['text'] = text
            return text

        walk(doc, False, None)
        return found

    def one(cls):
        return next((n for n in nodes() if cls in n['cls']), None)

    def rect(cls):
        node = one(cls)
        q = cdp.send('DOM.getBoxModel', {'nodeId': node['id']})['model']['border']
        return {'x': q[0], 'y': q[1], 'w': q[4] - q[0], 'h': q[5] - q[1]}

    def center(cls):
        r = rect(cls)
        return r['x'] + r['w'] / 2, r['y'] + r['h'] / 2

    def press(label):
        node = next(
            n
            for n in nodes()
            if n['layer'] == 'popover'
            and n['text'].strip() == label
            and 'data-layer' not in n['attrs']
        )
        q = cdp.send('DOM.getBoxModel', {'nodeId': node['id']})['model']['border']
        site.mouse.click((q[0] + q[4]) / 2, (q[1] + q[5]) / 2)
        site.wait_for_timeout(400)

    def mid(selector):
        box = site.locator(selector).first.bounding_box()
        return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2

    def shift_click(x, y):
        site.keyboard.down('Shift')
        site.mouse.move(x, y, steps=4)
        site.wait_for_timeout(120)
        site.mouse.down()
        site.mouse.up()
        site.wait_for_timeout(120)
        site.keyboard.up('Shift')
        site.wait_for_timeout(600)

    def kind():
        node = one('pop__kind')
        return None if node is None else node['text']

    def measure_entries():
        """The draft as the worker holds it — the entries a Build would send."""
        stored = sw.evaluate('async () => Object.values(await chrome.storage.session.get(null))')
        drafts = [v for v in stored if isinstance(v, dict) and isinstance(v.get('entries'), list)]
        return [e for d in drafts for e in d['entries'] if e.get('mode') == 'measure']

    site.bring_to_front()
    a = mid('[data-testid="cta-starter"]')
    b = mid('[data-testid="cta-team"]')

    # ---- Shift-click A, then B: one measure entry, two targets ----
    before = len(measure_entries())
    shift_click(*a)
    check(
        'a first Shift-click opens no popover — it only names the first element', one('pop') is None
    )
    shift_click(*b)
    check('a second Shift-click opens the distance popover', kind() == 'DISTANCE', str(kind()))
    press('+')
    press('Add change')
    site.wait_for_timeout(900)
    entries = measure_entries()
    check(
        'two Shift-clicks make exactly one measure entry',
        len(entries) == before + 1,
        f'{before} -> {len(entries)}',
    )
    if len(entries) > before:
        entry = entries[-1]
        marks = entry.get('intent', {}).get('marks', [])
        check(
            'it names two targets and carries a gap mark between them',
            len(entry.get('targets', [])) == 2
            and entry.get('intent', {}).get('kind') == 'measure'
            and len(marks) == 1
            and marks[0].get('kind') == 'gap'
            and marks[0].get('from') != ''
            and marks[0].get('to') != '',
            json.dumps({'targets': entry.get('targets'), 'marks': marks})[:300],
        )

    # ---- click A, step a value, Shift-click B: refused, nothing lost ----
    card = site.locator('.plan').first.bounding_box()
    site.mouse.click(card['x'] + 8, card['y'] + 8)
    site.wait_for_timeout(900)
    # The fixture's three cards are identical, so the scope question comes first.
    if kind() == 'SCOPE':
        press('Just this one')
    check('a plain click on a card opens the style popover', kind() == 'SPACING', str(kind()))
    press('+')
    stepped = one('stepper__value')['text']
    shift_click(*b)
    toast = one('toast')
    check(
        'a Shift-click over unsaved steps is refused, and says how to get out',
        toast is not None and toast['text'] == DIRTY_TOAST,
        'no toast' if toast is None else toast['text'],
    )
    still = one('stepper__value')
    check(
        'and the popover is still open with its stepped value',
        kind() == 'SPACING' and still is not None and still['text'] == stepped,
        f'kind={kind()} value={None if still is None else still["text"]!r}',
    )

    # ---- the drag handle moves the popover; the header text does not ----
    at = rect('pop')
    tx, ty = center('pop__sel')
    site.mouse.move(tx, ty)
    site.mouse.down()
    site.mouse.move(tx + 60, ty - 80, steps=6)
    site.mouse.up()
    site.wait_for_timeout(300)
    check(
        'a press-and-drag on the header text does not move the popover',
        rect('pop') == at,
        f'{at} -> {rect("pop")}',
    )
    hx, hy = center('pop__grip')
    site.mouse.move(hx, hy)
    site.mouse.down()
    site.mouse.move(hx + 60, hy - 80, steps=6)
    site.mouse.up()
    site.wait_for_timeout(300)
    moved = rect('pop')
    check(
        'the drag handle moves it',
        abs(moved['x'] - at['x'] - 60) < 2 and moved['y'] < at['y'],
        f'{at} -> {moved}',
    )
    check(
        'and the stepped value rode along — a drag is not a re-pick',
        one('stepper__value')['text'] == stepped,
    )

    # Leave it as it was found: Pick armed, nothing chosen.
    press('Cancel')
    check('the popover closes and Pick stays armed', one('pop') is None and one('hit') is not None)
