"""Branch and PR naming, plus the audit-body seam.

Lifted out of main.py verbatim (except for `_pr_naming`'s new optional
`audit_body`) so the shared naming rules — which EVERY runner PR flows through —
are testable and reviewable on their own. `main` re-exports all four names, so
`runner.main._pr_naming` and `main._branch_slug` keep working unchanged.
"""

import re
import unicodedata

# Everything below _AUDIT_CAP is dropped. The body is composed by the control plane
# from a CUSTOMER'S PAGE (URLs, DOM text, selectors, the designer's own notes) and is
# about to be handed to GitHub, whose PR body limit is 65536 characters — a claim that
# blows past it fails `gh pr create` outright, which would turn untrusted text into a
# delivery outage. Well under the limit, with the runner's own bullets ahead of it.
_AUDIT_CAP = 30_000

# Control characters (keep \t and \n) — a stray \r or \x1b mangles the rendered body.
_CTRL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
# HTML comment markers: an unbalanced `<!--` hides everything after it on GitHub, which
# is how untrusted text makes the runner's own bullets disappear from the audit surface.
_COMMENT = re.compile(r'<!--+|--+>')
# `#123` / `@name` — GitHub turns these into live issue references and real pings.
_REF = re.compile(r'(?<![\w`])([#@])(?=[A-Za-z0-9])')
# A line-leading git-trailer token (`Co-authored-by:`, `Closes:`). GitHub folds PR-body
# trailers into the squash commit, so untrusted text could forge authorship. The ZWSP
# lands INSIDE the token, where a trailer parser requires [A-Za-z0-9-], not after the
# colon (where it would still parse as a trailer with a funny value).
_TRAILER = re.compile(r'^([A-Za-z][A-Za-z0-9-]{0,40})(?=:[ \t])', re.MULTILINE)

_ZWSP = '​'


def sanitize_audit_body(text) -> str:
    """Bound and defang a control-plane-supplied audit body.

    This is the ONE place untrusted customer content crosses into a third party's
    rendering surface, so it is defanged here rather than trusted at the source: the
    text originates in a marked-up production page, and every hop between there and
    `gh pr create` is additive plumbing that could grow a new producer.
    """
    if not text or not str(text).strip():
        return ''
    out = _CTRL.sub('', str(text).replace('\r\n', '\n').replace('\r', '\n'))
    out = _COMMENT.sub('', out)
    out = _REF.sub(r'\1' + _ZWSP, out)
    out = _TRAILER.sub(r'\1' + _ZWSP, out)
    out = out.strip()
    if len(out) > _AUDIT_CAP:
        out = (
            out[:_AUDIT_CAP].rstrip() + f'\n\n_(audit body truncated at {_AUDIT_CAP} characters.)_'
        )
    return out


def requested_line(names) -> str:
    """`Requested by <names> in Varic`, or '' when nobody is named. A person types their own
    name, so only letters, digits and the punctuation names use survive: no markup, link,
    email address, ping or issue reference (`GH-12`) can be made from one."""
    kept = re.sub(r'@\S*', '', str(names or ''))
    kept = ''.join(c if c in " ,.'’-" or unicodedata.category(c)[0] in 'LMN' else ' ' for c in kept)
    kept = ' '.join(kept.split())[:120].strip(' ,')
    kept = re.sub(r'(\.(?=\S)|-(?=\d))', r'\1' + _ZWSP, kept)
    return f'Requested by {kept} in Varic' if kept else ''


def _naming_type(title: str) -> str:
    """'fix' when the ticket title reads like a bug ticket, else 'feat'."""
    if not title or not title.strip():
        return 'feat'
    keywords = r'\b(fix|fixes|fixed|bug|broken|crash|crashes|crashed|error|regression|500|fails|failing|failed|failure)\b'
    if re.search(keywords, title, re.IGNORECASE):
        return 'fix'
    return 'feat'


def _branch_type(branch: str) -> str:
    """'fix' or 'feat' when `branch` starts `fix/` or `feat/`, else ''. Twin of the control
    plane's `branch_naming.branch_type`: a title says what its branch says."""
    head = (branch or '').split('/', 1)[0].lower()
    return head if '/' in (branch or '') and head in ('fix', 'feat') else ''


def _branch_slug(title: str, max_len: int = 40) -> str:
    """Kebab-case slug safe for git refs: lowercase, non-[a-z0-9] runs → '-',
    no leading/trailing '-', truncated without leaving a trailing dash.
    Unicode/emoji-only or empty titles collapse to '' (caller falls back)."""
    if not title or not title.strip():
        return ''
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    return slug[:max_len].rstrip('-')


def _job_branch(ticket_titles, first_job_id: int) -> str:
    """Per-job work branch: 'feat|fix/<slug>-j<jobid>' from the first ticket title.

    The -j<jobid> suffix is MANDATORY, never drop it: the `gh pr view <branch>`
    idempotency guard and the ticket branch-stamping both rely on a unique,
    stable, per-job branch name (two tickets titled the same must not collide).
    Falls back to the legacy 'runner/job-<id>' when the claim carries no usable
    title (older control plane without ticket_titles, or a blank title)."""
    if ticket_titles and ticket_titles[0]:
        title = ticket_titles[0].strip()
        slug = _branch_slug(title)
        if slug:
            return f'{_naming_type(title)}/{slug}-j{first_job_id}'
    return f'runner/job-{first_job_id}'


# What each issue role says in the body. Many trackers auto-link on these words too.
_ISSUE_VERB = {'implements': 'Implements', 'relates': 'Relates to', 'parent': 'Part of'}
_ISSUE_KEY = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,30}-\d{1,12}')
_ISSUE_URL = re.compile(r'https?://[^\s()<>\[\]]{1,500}')


def issue_body_lines(issue_lines) -> list:
    """`Implements [UF-1394](url)` per claimed issue link, or the bare key with no URL.

    Off a JSON claim, so COERCED: an entry that is not a dict, a key that is not a key, or a
    URL that could break the markdown is dropped (the URL) or skipped (the rest) — never a
    raise inside delivery, after the branch is pushed."""
    out = []
    for item in issue_lines if isinstance(issue_lines, list) else []:
        if not isinstance(item, dict):
            continue
        key, url = str(item.get('key') or ''), str(item.get('url') or '')
        verb = _ISSUE_VERB.get(str(item.get('role') or 'implements'))
        if not verb or not _ISSUE_KEY.fullmatch(key):
            continue
        out.append(f'{verb} [{key}]({url})' if _ISSUE_URL.fullmatch(url) else f'{verb} {key}')
    return out


NO_TITLE = 'Changes from varic'
UNTITLED = 'Untitled task'


def _pr_naming(
    ticket_ids: list,
    ticket_titles,
    branch: str,
    audit_body=None,
    pr_title=None,
    review_notes=None,
    issue_lines=None,
    requested_by=None,
) -> tuple:
    """(pr_title, pr_body) from the claim's ticket_titles (parallel to ticket_ids,
    MAY be shorter/absent on an older control plane — every ticket id still gets
    a body bullet).

    The conventional title is gated on the SAME predicate as _job_branch — a
    non-empty _branch_slug — so a legacy branch (blank/emoji-only first title)
    pairs with a plain title: the first title as written, else NO_TITLE. Varic's own
    ticket ids appear in neither the title nor the body — the body lists titles only.

    `pr_title` is a title the CONTROL PLANE already rendered from the project's
    `pr_title_template` (FB-5 Phase 3 D5). It arrives as a FINISHED STRING, never as a
    template: the runner has neither the variables nor any business learning a template
    language, and a second renderer here would be a third copy of rules that already exist
    twice. STRICTLY ADDITIVE and the same skew posture as `audit_body` — absent, blank, or
    an older control plane, and the composition below is byte-identical to what this
    function has always produced. It replaces only the TITLE; the ticket bullets and the
    `Branch:` line are the runner's own provenance and stay exactly where they are (R188).

    `audit_body` is the control plane's own description for this PR (today: the
    Chrome-extension arc's audit surface, CHROME_EXTENSION_ARCHITECTURE §3.3, where
    there is no automated verification and the body is the ONLY thing a reviewer
    has). STRICTLY ADDITIVE: absent — an older control plane, or any ordinary
    ticket — and the title and body are byte-identical to what this function has
    always produced. It is APPENDED, never substituted: the ticket bullets and the
    branch line are the runner's own provenance and untrusted text must not be able
    to displace them.

    `review_notes` is `{ticket id: why it was not reviewed}` for the tickets in this pull
    request whose review could not run. Each gets a line under its own bullet; a ticket
    that was reviewed, and a caller that passes nothing, leave the body as it always was.

    `issue_lines` is the workstream's issue links off the claim (`[{key, url, role}]`), each
    a line after the `Branch:` line. Absent — an older control plane, or no issue — and the
    body is byte-identical.

    `requested_by` names who asked for the work, as the body's first line. Not known, and the
    body is byte-identical.
    """
    titles = ticket_titles or []
    first_title = titles[0].strip() if titles else ''
    if first_title and _branch_slug(first_title):
        ptype = _branch_type(branch) or _naming_type(first_title)
        if len(ticket_ids) == 1:
            composed = f'{ptype}: {first_title[:120]}'
        else:
            composed = f'{ptype}: {first_title[:120]} (+{len(ticket_ids) - 1} more)'
    else:
        composed = first_title or NO_TITLE
    # COERCED, not trusted: `pr_title` arrives off a JSON claim (`data.get('pr_title')`), and a
    # skewed control plane sending a number or an object would raise AttributeError here — INSIDE
    # `deliver_to_github`, after the branch is already pushed, so the work lands with no pull
    # request at all. `sanitize_audit_body` takes the same posture on the same kind of input.
    title = str(pr_title or '').strip() or composed
    bullets = []
    for i, tid in enumerate(ticket_ids):
        t = titles[i].strip() if i < len(titles) else ''
        bullets.append(f'- {t or UNTITLED}')
        if (review_notes or {}).get(tid):
            bullets.append(f'  - ⚠ Not reviewed: {review_notes[tid]}')
    pr_body = '\n'.join(bullets) + f'\n\nBranch: `{branch}`'
    asked = requested_line(requested_by)
    if asked:
        pr_body = f'{asked}\n\n{pr_body}'
    issues = issue_body_lines(issue_lines)
    if issues:
        pr_body += '\n\n' + '\n'.join(issues)
    extra = sanitize_audit_body(audit_body)
    if extra:
        pr_body += '\n\n---\n\n' + extra
    return title, pr_body


def ticket_key(ticket: dict) -> str:
    """The issue key inside the claim's head (`PROJ-1` of `feat(PROJ-1):`), else the head bare:
    what a `Refs:` trailer carries when the repo's convention will not lead with the head."""
    head = str(ticket.get('_commit_prefix') or '').strip()
    found = re.search(r'\b[A-Z][A-Z0-9_]*-\d+\b', head)
    return found.group(0) if found else head.strip(':-| ')


def commit_message(ticket: dict, subject: str = '') -> str:
    """`<head> <subject>` for a commit the runner writes. The head is the claim's
    `commit_prefix` for this ticket (stamped on it as `_commit_prefix`, the workstream's ticket
    key by default), else the subject alone: Varic's own ids stay out of the history. COERCED
    like `pr_title`: it comes off a JSON claim. `subject` defaults to the first title line."""
    if not subject:
        title = (ticket.get('title') or ticket.get('what_to_do') or '').strip().splitlines()
        subject = (title[0].lstrip('# ').strip() if title else '') or 'apply agent changes'
    head = str(ticket.get('_commit_prefix') or '').strip()
    return f'{head} {subject}' if head else subject
