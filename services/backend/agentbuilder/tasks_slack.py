"""Slack plumbing the workflow tasks lean on: which connection owns a run, who
may approve it, which channels are allowed, and the two best-effort thread posts.

Lifted verbatim out of `tasks.py` (2026-08-22 file-size paydown). A LEAF — every
import in here is FUNCTION-LOCAL (that is how it was written), so the module
imports nothing at all and cannot cycle. It also means `patch(
'agentbuilder.slack.SlackClient')` still lands: these bodies resolve `.slack` at
CALL time, exactly as they did in `tasks.py`.
"""


def _maybe_post_slack_approval(run):
    """If a Slack-originated run just parked at an approval gate, post Approve/Reject
    buttons into the thread — so it can be approved from Slack (DevTools still works
    too). No-op for non-Slack runs or a run parked on something other than a gate."""
    from .models import NodeRun
    from .slack import SlackClient, approval_blocks

    node_runs = list(run.node_runs.all())
    trig = next((nr.outputs for nr in node_runs if nr.node_type == 'trigger'), {}) or {}
    if trig.get('via') != 'slack':
        return
    gate = next(
        (
            nr
            for nr in node_runs
            if nr.node_type == 'gate' and nr.status == NodeRun.Status.AWAITING_APPROVAL
        ),
        None,
    )
    if not gate:
        return
    channel, thread_ts = trig.get('channel'), trig.get('thread_ts')
    summ = next((nr.outputs for nr in node_runs if nr.node_id == 'summarize'), {}) or {}
    objective = summ.get('output') or next(
        (p.get('summary') for p in (gate.outputs or {}).get('proposals', []) if p.get('summary')),
        'this change',
    )
    conn = _run_slack_connection(run)
    token = (conn.secret_config or {}).get('bot_token') if conn else None
    if not (token and channel):
        return
    try:
        SlackClient(token).post_message(
            channel,
            'Ready to build — approve to start.',
            thread_ts=thread_ts,
            blocks=approval_blocks(objective, run.id),
        )
    except Exception as exc:  # best-effort — Slack/network/JSON error must not fail the run
        print(f'[slack] approval post failed: {exc}', flush=True)


def _run_slack_connection(run):
    """The run's workspace's Slack connection -- a workspace holds one (R617) -- if a run may
    spend it. The one reader for a run: the approval post and the thread replies alike.

    `enabled=True` because this lookup goes STRAIGHT TO THE ROW rather than through
    `credentials_core.resolve` — the resolver governs GitHub and Anthropic, and Slack has no
    registry row at all, so nothing else here would honour a turn-off. A user who switched
    Slack off and then watched a run post to their channel anyway would be right to conclude
    the switch is decorative.
    """
    from devtools.connection_scope import first

    return first(run.project, 'slack', enabled=True)


def _maybe_notify_slack_building(run):
    """After a Slack run's gate is approved and it parks on the coding run, tell the
    thread it's building — so the DevTools-approve path isn't silent until the PR.
    (The Slack Approve button posts its own "building now", so this only fills the
    web-approval gap.) Best-effort."""
    from .models import NodeRun
    from .slack import SlackClient

    node_runs = list(run.node_runs.all())
    trig = next((nr.outputs for nr in node_runs if nr.node_type == 'trigger'), {}) or {}
    if trig.get('via') != 'slack':
        return
    coding = next(
        (
            nr
            for nr in node_runs
            if nr.node_type == 'launch_run' and nr.status == NodeRun.Status.AWAITING_APPROVAL
        ),
        None,
    )
    if not coding:
        return
    conn = _run_slack_connection(run)
    token = (conn.secret_config or {}).get('bot_token') if conn else None
    channel, thread_ts = trig.get('channel'), trig.get('thread_ts')
    if not (token and channel):
        return
    try:
        SlackClient(token).post_message(
            channel,
            "🔨 On it — writing the code now. I'll drop the PR here when it's ready.",
            thread_ts=thread_ts,
        )
    except Exception as exc:  # best-effort
        print(f'[slack] building-now post failed: {exc}', flush=True)


def _run_team_id(run):
    """The Slack workspace that owns this run's project — for tenant binding."""
    conn = _run_slack_connection(run)
    return (conn.public_config or {}).get('team_id') if conn else None


def _approver_allowlist(conn):
    """Slack user ids allowed to approve paid runs (public_config.approvers,
    list or comma/space string). Empty ⇒ anyone in the channel may approve."""
    raw = (conn.public_config or {}).get('approvers') if conn else None
    if isinstance(raw, list):
        return {str(u).strip() for u in raw if str(u).strip()}
    if isinstance(raw, str):
        return {u.strip() for u in raw.replace(',', ' ').split() if u.strip()}
    return set()


def _resolve_slack_connection(team_id, channel):
    """The workspace's Slack Connection for this Slack team: match on public_config.team_id,
    else the sole Slack connection (dogfood single-workspace). Never guesses across multiple
    workspaces. Only a workspace's row (`project` NULL) acts: integrations have no project
    rung (agentbuilder 0023).
    """
    from credentials_core import row_state, usable
    from devtools.connection_scope import mode_of

    from .models import Connection

    # `enabled=True` for the reason `_run_slack_connection` states: this reads the row
    # directly, so a turn-off is honoured here or nowhere. A disabled connection also
    # stops making a live one look AMBIGUOUS.
    #
    # `usable(...)` drops the third kind of row that must not act OR obstruct: one whose
    # GRANT IS GONE. Slack's revoke now MARKS the row expired instead of deleting it (the
    # settings on it are worth keeping), so for the first time a dead row outlives its
    # token — and an expired row that stayed in this list would both hold a token Slack
    # has already refused and make a freshly reconnected sibling look ambiguous, dropping
    # every mention in silence. Slack has no registry row, so `credentials_core.resolve`
    # never sees this lookup; the shared predicate is applied here or nowhere.
    #
    # A ROW WITH NO `team_id` IS UNREACHABLE BY THE REVOKE, so it may not route either.
    # `tokens_revoked` matches on the team, `token_expires_at` and `refresh_token` have no
    # reader anywhere in this repo, and there is no probe for a Slack token — so the webhook
    # is the ONLY signal a grant has died. A teamless row therefore holds a bot token nothing
    # in the product can ever mark dead, and would go on spending it after Slack killed it.
    conns = [
        c
        for c in Connection.objects.filter(integration='slack', enabled=True, project__isnull=True)
        if usable(row_state(c.public_config, 'slack', mode_of(None)))
        and (c.public_config or {}).get('team_id')
    ]
    if team_id:
        matches = [c for c in conns if (c.public_config or {}).get('team_id') == team_id]
        if len(matches) > 1:
            # Ambiguous: >1 project claims this workspace. Refuse rather than pick
            # arbitrarily (the OAuth callback prevents this, but be safe on the read).
            print(
                f'[slack] AMBIGUOUS: {len(matches)} connections claim team {team_id} — refusing',
                flush=True,
            )
        # ZERO MATCHES IS AN ANSWER, NOT A REASON TO GUESS. The event NAMED a workspace; if
        # we hold no row for it, falling through to "the only Slack connection" routes a
        # stranger's mention into whichever project happens to be the one — a cross-tenant
        # misroute that got more likely, not less, the moment rows stopped being deleted.
        # The fallback below is for the dogfood case where no team was supplied at all.
        return matches[0] if len(matches) == 1 else None
    return conns[0] if len(conns) == 1 else None


def _allowed_channels(public_config):
    """The channel allowlist, tolerating either a JSON list (API/shell) or a
    comma/space-separated string (the web Integrations form). Empty ⇒ deny all."""
    raw = (public_config or {}).get('channels')
    if isinstance(raw, list):
        return [str(c).strip() for c in raw if str(c).strip()]
    if isinstance(raw, str):
        return [c.strip() for c in raw.replace(',', ' ').split() if c.strip()]
    return []


#: What a mention we REFUSE is told, once. `<#C…>` renders as the channel's own name in
#: Slack and degrades to the raw id when the bot cannot see it — either way the channel is
#: NAMED, because "this channel" is unactionable in a thread someone reads later. The
#: remedy names the field it is actually called in the UI ("Allowed channels", the Slack
#: pane of Integrations), so the sentence and the screen cannot drift into disagreeing.
CHANNEL_NOT_ALLOWED = (
    "I'm not set up to answer in <#{channel}> yet. To let me in, add the channel ID "
    '`{channel}` to "Allowed channels" on the Slack connection in Integrations, then '
    'mention me again.'
)

#: A week, not the dedup default of an hour. The unit here is the CHANNEL, not the retry
#: window: two mentions a day apart in one channel are the same misconfiguration, and being
#: told twice reads as a bot that is not listening.
_DENY_LATCH_TTL_S = 7 * 24 * 3600

NO_ONE_PROJECT = (
    "I can't tell which project a mention in <#{channel}> is for: this Slack serves a varic "
    'workspace with more than one project (or none), and a mention names no repo. Ask one '
    "of the workspace's agents here instead."
)


def _say_channel_not_allowed(token, channel, thread_ts, notice=CHANNEL_NOT_ALLOWED, tag='deny'):
    """Tell the thread, ONCE, why a mention we matched to a connection is going unanswered:
    `notice` (by default, the channel is not allowed; `tag` keeps each notice's latch its own).

    A dropped mention used to say nothing at all, anywhere — so a product that was merely
    unconfigured looked dead (uat, 2026-09-13). This does not change the deny-by-default
    rule; it ends its silence.

    ONLY for a mention that RESOLVED to a connection. A mention from a workspace we hold no
    row for is a different case and must stay quiet: an unknown workspace is not ours to
    answer in, and we have no token to answer with.

    TWO LATCHES, AND THE COARSE ONE IS THE ONE THAT MATTERS. Per-thread alone kept the
    promise only for a threaded conversation: a TOP-LEVEL mention has no `thread_ts`, so it
    falls back to its own `ts` and mints a fresh key every time — five people asking varic
    something in one channel got five identical notices. The per-channel key is what makes
    "once" true for how people actually mention a bot, and the pair is passed to one call
    because `_slack_dedup_seen` already answers "was ANY of these seen" while marking all of
    them. A channel is told at most once a week; a different channel is a different question
    and is still told.

    The latch is the webhook's own redis dedup — one mechanism for "have I already handled
    this?", not a second one — taken BEFORE the post and RELEASED if the post fails. Both
    halves are load-bearing and they trade against each other: taking it first means a double
    delivery cannot print twice, and releasing it on failure means one transient
    `ratelimited` does not buy seven days of the exact silence this change exists to end. A
    rare duplicate is a bot repeating itself once; a held latch is the product looking dead
    again. `on_error=True` is the same judgement for the outage case, from the other side: if
    the latch cannot be taken at all we say NOTHING rather than say it on every mention.
    Reached through `aw` so a test patching `agentbuilder.api_workflow._slack_dedup_seen`
    steers this call too.
    """
    from .api_workflow_ns import aw
    from .slack import SlackClient

    if not token:
        return False
    keys = (f'{tag}:{channel}:{thread_ts}', f'{tag}:{channel}')
    if aw._slack_dedup_seen(*keys, ttl=_DENY_LATCH_TTL_S, on_error=True):
        return False
    try:
        SlackClient(token).post_message(
            channel, notice.format(channel=channel), thread_ts=thread_ts
        )
    except Exception as exc:
        # `Exception` and not `SlackError`, like every other best-effort post here: a
        # notice explaining a refusal must never itself become the failure. `not_in_channel`
        # is the ordinary case (we were never invited to the channel we are declining).
        aw._slack_dedup_clear(*keys)  # a latch taken for work that failed is given back
        print(f'[slack] channel-not-allowed notice failed: {exc}', flush=True)
        return False
    return True


_SLACK_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}


def _slack_images(event, token):
    """Download image attachments on a mention (base64) so the agent can SEE them —
    e.g. a screenshot/mockup to build from. Non-images and huge files are skipped;
    capped at 4. Needs the files:read scope."""
    import base64

    from .slack import SlackClient

    if not token:
        return []
    out = []
    for f in (event.get('files') or [])[:4]:
        mt = f.get('mimetype', '')
        url = f.get('url_private_download') or f.get('url_private')
        if mt not in _SLACK_IMAGE_TYPES or not url:
            continue
        try:
            raw = SlackClient(token).download(url)
            out.append({'media_type': mt, 'data': base64.b64encode(raw).decode()})
        except Exception as exc:  # skip a bad file, never fail the mention
            print(f'[slack] image download skipped: {exc}', flush=True)
    return out


def _compose_slack_text(mention, thread, include_bot=False, repo=''):
    """Build a lane's input with the ground truth LEADING: the @varic request and the
    thread root come first so a token cap can't truncate the actual ask away. `repo` is
    prefixed here rather than by the caller so BOTH renderings carry it — the answerer
    that loses it goes back to asking "which repo?".

    TWO RENDERINGS, BECAUSE THE TWO LANES WANT OPPOSITE THINGS. The default drops varic's
    own messages, and that exclusion is load-bearing for `summarize`: the bot's own
    diagnosis must never become the objective a coding run is built from. It was applied to
    every lane, though, including the one where varic's last reply IS the context — so
    "@varic can you give technical details" reached the answerer with no answer to add
    detail to, and it re-derived the first reply from scratch instead of elaborating on it.

    `include_bot=True` puts them back, MARKED as varic's own, so the model can tell what it
    already said from what a person said. Only the answer lane binds it; `summarize` keeps
    the bot-free text it has always had.
    """
    root = (thread[0]['text'] if thread else mention) or ''
    lines = [
        f'REQUEST (the @varic mention): {mention}',
        f'THREAD ROOT: {root}',
        '',
        'THREAD (oldest first; your own earlier replies are marked):'
        if include_bot
        else 'THREAD (human messages, oldest first):',
    ]
    for m in thread:
        is_bot = bool(m.get('bot'))
        if is_bot and not include_bot:
            continue
        txt = (m.get('text') or '').strip()
        if txt:
            lines.append(f'- YOU (varic, earlier): {txt}' if is_bot else f'- {txt}')
    body = '\n'.join(lines)
    return f'CONNECTED REPO: {repo}\n\n{body}' if repo else body


#: What a SECOND press is told. The detail is posted once and once only, so a later press
#: has nothing left to post — and silence after pressing a button reads as a broken button.
#: Ephemeral, because it is addressed to the presser and not to the channel, and it names
#: where the answer is rather than apologising for anything.
DETAILS_ALREADY_IN_THREAD = 'Already posted — the technical details are up in this thread.'

#: What a press answers with when the run's rows are gone or the model left the field
#: empty. Ephemeral rather than threaded: a channel does not need to read that somebody
#: asked for a detail we no longer hold.
NO_DETAILS_LEFT = (
    "I don't have the technical detail for that one any more. Ask again in the thread "
    'and I will work it out afresh.'
)


def _reveal_details(run_id, ref, response_url, channel, thread_ts, team_id=None):
    """Reveal the TECHNICAL half of an answer — IN THE THREAD.

    IT USED TO BE EPHEMERAL, and the reasoning was that a channel should not be made to
    scroll past file names. That was overruled: a reply only one person can see is a fact
    the conversation does not then have, and the person pressing the
    button is asking for the detail INSIDE the conversation they are having. R341's bullet
    was rewritten to match; nothing was blessed, so nothing was un-blessed.

    ONE POST, and the latch is what makes that true — taken under `select_for_update`
    BEFORE the post, on the reply step's own row, because at-most-once beats at-least-once
    when the cost of the extra one is a channel reading the same engineering detail twice.
    A SECOND press is not silence: it gets an ephemeral pointer saying the detail is
    already up the thread.

    EPHEMERAL IS NOW THE FALLBACK RATHER THAN THE PATH. If the thread post cannot happen —
    no bot token, or Slack refuses — the detail still reaches the one person who pressed,
    through the `response_url`, and the latch is GIVEN BACK so the next press can try the
    thread again. A latch burned on a post that never happened loses the detail for good.

    THE BUTTON IS DELIBERATELY LEFT AS IT IS. Nothing calls `chat.update`, so it goes on
    offering a detail that is already public — a small lie, and the cheaper honest options
    are both worse. `chat.update` needs the reply message's `ts` persisted on the step and
    a new client method; `replace_original` through the `response_url` needs the original
    text re-sent and dies on exactly the expired-url case where a stale button matters
    most. The pointer already stops a press being a no-op, and the detail it points at is
    visible in the same thread.

    EVERY CHECK BELOW FAILS CLOSED, and the tenant one used to fail open. `owner_team` is
    None whenever the project's Slack connection is disabled or the run came from DevTools,
    and `if team_id and owner_team and team_id != owner_team` reads that as "no objection" —
    so the technical half of any such run was readable from any workspace that could forge a
    click. Absent proof is not proof. And a workspace is not fine enough on its own: two
    projects can share one, so the reveal is bound to the CHANNEL and THREAD the run was
    actually triggered from, and to a node that exists in this run's own graph.
    """
    from django.db import transaction

    from .helpers import _trigger_field
    from .models import NodeRun, WorkflowRun
    from .slack import POST_LIMIT, SlackClient, clip, post_to_response_url, to_mrkdwn

    node_id, _, field = str(ref or '').partition('.')
    run = WorkflowRun.objects.filter(id=run_id).first()
    if run is None or not (node_id and field):
        return 'no run'
    owner_team = _run_team_id(run)
    if not (team_id and owner_team) or team_id != owner_team:
        return 'wrong tenant'
    # The workspace is not fine-grained enough: two projects on one workspace would each be
    # able to read the other's. The run says which channel and thread it came from.
    where = {k: _trigger_field(run, k) for k in ('channel', 'thread_ts')}
    if not where['channel'] or where['channel'] != channel:
        return 'wrong channel'
    if where['thread_ts'] and thread_ts and where['thread_ts'] != thread_ts:
        return 'wrong thread'
    # …and the node must be one this run's own graph actually declares, so a value naming
    # somebody else's step cannot be used to read a row by id.
    spec = run.spec if isinstance(run.spec, dict) else {}
    if node_id not in {n.get('id') for n in (spec.get('nodes') or [])}:
        return 'unknown node'

    def whisper(body):
        """To the presser alone, through the interaction's own url."""
        return post_to_response_url(
            response_url,
            {'response_type': 'ephemeral', 'replace_original': False, 'text': to_mrkdwn(body)},
        )

    nr = NodeRun.objects.filter(run_id=run_id, node_id=node_id).order_by('-id').first()
    raw = str(((nr.outputs if nr and isinstance(nr.outputs, dict) else {}) or {}).get(field) or '')
    text = clip(raw.strip(), POST_LIMIT)
    if not text:
        return 'ephemeral' if whisper(NO_DETAILS_LEFT) else 'undeliverable'
    with transaction.atomic():
        locked = NodeRun.objects.select_for_update().filter(pk=nr.pk).first()
        outputs = (locked.outputs if isinstance(locked.outputs, dict) else {}) or {}
        if outputs.get('details_in_thread'):
            whisper(DETAILS_ALREADY_IN_THREAD)
            return 'already in thread'
        locked.outputs = {**outputs, 'details_in_thread': True}
        locked.save(update_fields=['outputs'])
    conn = _run_slack_connection(run)
    token = (conn.secret_config or {}).get('bot_token') if conn else ''
    if token:
        try:
            SlackClient(token).post_message(channel, to_mrkdwn(text), thread_ts=thread_ts)
            return 'thread'
        except Exception as exc:
            # `Exception`, not `SlackError`: a timeout leaves the latch burned just as
            # surely as an `ok:false` does, and the whole point of releasing it is that the
            # detail is not lost. Same judgement as every other best-effort post here.
            print(f'[slack] details thread post failed: {exc}', flush=True)
    _release_details_latch(nr.pk)
    return 'ephemeral' if whisper(text) else 'undeliverable'


def _release_details_latch(pk):
    """Give the at-most-once latch back — a latch taken for a post that never happened
    would buy permanent silence on the one path that exists to end it."""
    from django.db import transaction

    from .models import NodeRun

    with transaction.atomic():
        row = NodeRun.objects.select_for_update().filter(pk=pk).first()
        out = (row.outputs if isinstance(row.outputs, dict) else {}) or {}
        row.outputs = {k: v for k, v in out.items() if k != 'details_in_thread'}
        row.save(update_fields=['outputs'])


#: What the thread is told when more than one workflow claimed the mention. Names both
#: sides, because "one of your workflows was skipped" is unactionable — the person has to
#: know WHICH one to go and repoint. No ids and no jargon: these are the names as they read
#: in the Workflows list, and "listens for @mentions" is the trigger in the words the
#: picker uses, not `slack.mention`.
ONE_WORKFLOW_RAN = (
    'Ran *{winner}*. Skipped {skipped} — {pronoun} also {listens} for @mentions in this '
    "project. Point {object} at a different trigger if that wasn't what you wanted."
)


def _say_only_one_workflow_ran(token, channel, thread_ts, winner, skipped) -> bool:
    """Tell the thread which workflow answered and which ones did not.

    ONLY on the abnormal path — with a single claimant nothing is posted, because a notice
    on the normal path is just noise in every conversation the product has. Best-effort in
    the same shape as every other post in this module: no token or a Slack failure loses the
    NOTICE, never the run that already started. Not latched like the deny notice: a second
    workflow pointed at Slack is a live misconfiguration a person can fix in one click, and
    a week of silence about it would be the same "product looks dead" failure from the other
    side.
    """
    from .slack import SlackClient

    if not token or not skipped:
        return False
    names = [f'*{d.name}*' for d in skipped]
    listed = names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'
    one = len(names) == 1
    text = ONE_WORKFLOW_RAN.format(
        winner=winner.name,
        skipped=listed,
        pronoun='it' if one else 'they',
        listens='listens' if one else 'listen',
        object='it' if one else 'them',
    )
    try:
        SlackClient(token).post_message(channel, text, thread_ts=thread_ts)
    except Exception as exc:  # a notice about a run must never break the run
        print(f'[slack] one-workflow-ran notice failed: {exc}', flush=True)
        return False
    return True
