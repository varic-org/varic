"""Which issue a Slack thread's work implements (issue keys, phase 4).

Keys are read off the thread's people's messages (`issue_keys.keys_in`) — never a tracker
search. One key is used as is; several are asked about on the approval message, one button
each plus "Create a new ticket" (`slack.approval_blocks`); none means a new issue, when agents
may create one. The choice rides `WorkflowRun.trigger_payload` (`issue_key` / `create_issue`)
into `launch_run`, which gives the run's workstream that issue (`tracker_agents.give`).
"""

from devtools.issue_keys import keys_in

from .slack import NEW_ISSUE


def thread_issue(mention, thread) -> dict:
    """The issue a Slack thread's work implements, read off its people's messages (never a
    tracker search): one key is used as is; several are asked about on the approval message
    (`slack.approval_blocks`); none means a new issue, when agents may create one."""
    keys = keys_in(*(m['text'] for m in thread if not m['bot']), mention)
    if len(keys) == 1:
        return {'issue_keys': keys, 'issue_key': keys[0]}
    return {'issue_keys': keys, 'create_issue': not keys}


def pick_issue(run, choice) -> bool:
    """Record the issue a Slack approver picked for `launch_run` to implement: one of the
    keys the thread wrote, or a new one (`slack.NEW_ISSUE`). False for anything else."""
    payload = dict(run.trigger_payload or {})
    if choice == NEW_ISSUE:
        payload.update(issue_key='', create_issue=True)
    elif choice in (payload.get('issue_keys') or []):
        payload.update(issue_key=choice, create_issue=False)
    else:
        return False
    run.trigger_payload = payload
    run.save(update_fields=['trigger_payload'])
    return True
