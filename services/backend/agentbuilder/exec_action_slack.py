"""The Slack half of `ActionExec` — the two capabilities that write into a thread.

Lifted out of `exec_action.py` when the reaction step pushed it past the 500-line ceiling
(CONTRIBUTING §3b), and split HERE because this is a domain seam rather than a line count:
everything left in the parent talks to GitHub, and these two talk to Slack.

Plain functions bound onto the class by `exec_action.py`
(`ActionExec._slack_reply = exec_action_slack._slack_reply`), the same shape
`exec_agent_shaped` uses — so every call site and every test keeps saying
`self._slack_reply(...)`. Both Slack imports stay FUNCTION-LOCAL, which is what keeps
`patch('agentbuilder.slack.SlackClient')` landing on the real call.
"""

from devtools import connection_scope

from .helpers import NO_ANSWER, _trigger_field
from .rb_ns import rb


def _slack_react(self, ctx):
    """👀 on the message that asked, the moment the run starts.

    A REACTION rather than a reply, because the thread belongs to the people in it:
    "seen" is worth one second and no line. What it cannot say — that a change will be
    drafted for a human to approve — is still said by the lane acks further down the
    graph, which is why this replaces neither of them.

    IT DEGRADES ON ONE ERROR AND ONLY ONE. `reactions:write` is a scope varic only
    started asking for, so a workspace authorized before it holds a token without it and
    Slack answers `missing_scope`. That case posts `fallback_body` instead, so an old
    install keeps acknowledging and a re-installed one starts reacting, with no flag and
    no migration between them. Every other Slack error is reported as the failure it is
    — degrading on all of them would turn a dead token into a cheerful message nobody
    could act on. `already_reacted` never reaches here: the client counts it as success,
    so a redelivery cannot produce a second post.
    """
    from .slack import SlackClient, SlackError, to_mrkdwn

    conn = connection_scope.first(self.project, 'slack', enabled=True)
    if conn is None:
        ctx.emit({'kind': 'skipped', 'reason': 'no Slack connection turned on for this project'})
        return {'reacted': False, 'note': 'no slack connection'}
    token = (conn.secret_config or {}).get('bot_token') or ''
    channel = ctx.config.get('channel') or _trigger_field(ctx.run, 'channel')
    # The message that ASKED. `thread_ts` is the root of the thread — in a long one
    # that is someone else's message from hours ago, and marking it answers nobody.
    ts = ctx.config.get('ts') or _trigger_field(ctx.run, 'ts')
    emoji = (str(ctx.config.get('emoji') or 'eyes')).strip().strip(':')
    if not (token and channel and ts):
        ctx.emit({'kind': 'skipped', 'reason': 'slack reaction needs a bot_token, channel and ts'})
        return {'reacted': False, 'note': 'missing token/channel/ts'}
    client = SlackClient(token)
    try:
        client.add_reaction(channel, ts, emoji)
    except SlackError as exc:
        body = str(ctx.config.get('fallback_body') or '')
        if str(exc) != 'missing_scope' or not body:
            raise RuntimeError(f'slack reaction failed: {exc}')
        ctx.emit(
            {
                'kind': 'action',
                'integration': 'slack',
                'capability': 'react',
                'reacted': False,
                'note': 'this workspace has not granted reactions:write — said it in '
                'words instead. Re-install varic in Slack to get the reaction.',
            }
        )
        thread_ts = ctx.config.get('thread_ts') or _trigger_field(ctx.run, 'thread_ts') or ts
        try:
            client.post_message(channel, to_mrkdwn(body), thread_ts=thread_ts)
        except SlackError as post_exc:
            raise RuntimeError(f'slack post failed: {post_exc}')
        return {'reacted': False, 'posted': True, 'channel': channel, 'note': 'missing_scope'}
    ctx.emit(
        {
            'kind': 'action',
            'integration': 'slack',
            'capability': 'react',
            'channel': channel,
            'emoji': emoji,
        }
    )
    return {'reacted': True, 'channel': channel, 'ts': ts, 'emoji': emoji}


def _slack_reply(self, ctx):
    """Post a threaded reply into the Slack thread the mention came from.

    Renders ALL launch_run terminal outcomes (PR link / branch-only / failed)
    so a thread never ends in silence — including the TTL-reaper un-park, which
    resumes with run_status='failed'. channel/thread_ts are bound from the
    trigger payload in the seed graph; we fall back to the trigger NodeRun's
    output if a binding is missing. Outbound broadcast tokens are neutralized.

    `details_field` names a field on the step FEEDING this one — the answerer's `technical`,
    the investigator's `detail`. When it holds something, the message goes out with a "Show
    technical details" button and the text is re-published on THIS step's own outputs, which
    is what the button points at. When it holds nothing, there is no button: one that reveals
    an empty string is worse than none, and it is the one thing a reader cannot find out
    without pressing it.

    A FIELD NAME AND NOT A NODE REFERENCE, deliberately. A `{{ binding }}` would splice the
    whole technical answer into this node's config, and a missing field would fail the reply
    outright — silence in a thread. A `<node>.<field>` string would be a reference the
    canvas's copy-a-workflow transform has to learn to rewrite, and the Slack debug lane is
    a recorded copy of another default's steps: a value that differed between the two would
    make the seed stop being that transform's output."""
    from .slack import SlackClient, SlackError, answer_blocks, clip, to_mrkdwn

    # `enabled=True`: read directly, not through `credentials_core.resolve`, so a
    # turn-off is honoured here or nowhere. Skipping is already this node's answer to
    # "there is no Slack connection", and "the one there is is switched off" is the same
    # answer for the user's own reason.
    conn = connection_scope.first(self.project, 'slack', enabled=True)
    if conn is None:
        ctx.emit({'kind': 'skipped', 'reason': 'no Slack connection turned on for this project'})
        return {'posted': False, 'note': 'no slack connection'}
    token = (conn.secret_config or {}).get('bot_token') or ''
    channel = ctx.config.get('channel') or _trigger_field(ctx.run, 'channel')
    thread_ts = ctx.config.get('thread_ts') or _trigger_field(ctx.run, 'thread_ts')
    body = ctx.config.get('body') or rb._slack_body(ctx.config.get('input'))
    if not (token and channel and body):
        ctx.emit({'kind': 'skipped', 'reason': 'slack reply needs a bot_token, channel and body'})
        return {'posted': False, 'note': 'missing token/channel/body'}
    field = (ctx.config.get('details_field') or '').strip()
    inp = ctx.config.get('input')
    details = str((inp.get(field) if field and isinstance(inp, dict) else '') or '').strip()
    # NO BUTTON OVER AN APOLOGY. If the step produced no readable answer, `body` is the
    # fixed sentence — and hanging "Show technical details" off it would offer the
    # engineering half of an answer that does not exist, to a reader the plain half was
    # written for.
    if body == NO_ANSWER:
        details = ''
    body = clip(body)
    blocks = answer_blocks(body, ctx.run.id, ctx.node_id) if details else None
    try:
        SlackClient(token).post_message(
            channel, to_mrkdwn(body), thread_ts=thread_ts, blocks=blocks
        )
    except SlackError as exc:
        raise RuntimeError(f'slack post failed: {exc}')
    ctx.emit(
        {
            'kind': 'action',
            'integration': 'slack',
            'capability': 'reply',
            'channel': channel,
            'thread_ts': thread_ts,
        }
    )
    return {
        'posted': True,
        'channel': channel,
        'thread_ts': thread_ts,
        # The durable copy the button reads back, on THIS step, because the click may
        # arrive an hour later in another process long after the run finished.
        **({'details': details} if details else {}),
    }
