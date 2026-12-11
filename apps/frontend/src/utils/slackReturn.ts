// What "Add to Slack" says when the browser comes back: `?slack=connected|error[&reason=<code>]`
// on SLACK_OAUTH_SUCCESS_URL (the Integrations tab, where the button is). The reason codes
// are the callback's own guard names (agentbuilder/api_workflow_slack_oauth.py `_back`): "please
// try again" alone sent people round the same loop forever for the failures a retry cannot fix.
//
// A leaf, like githubReturn.ts: no react, no router (apps/frontend/test/slack_return.test.mjs).

export const SLACK_REASONS: Record<string, string> = {
  team_bound_elsewhere: 'This Slack workspace is already connected to another Varic workspace. Disconnect it there first, then try again.',
  workspace_has_another_team: 'This Varic workspace is already connected to a different Slack workspace. A Varic workspace holds one Slack workspace: disconnect that one in Integrations first.',
  not_a_member: 'You don’t have access to that workspace any more — ask a workspace admin, then try again.',
  expired_state: 'The install took too long and expired. Click “Add to Slack” again — it’s valid for 15 minutes.',
  slack_denied: 'Slack access was declined, so nothing was connected.',
  exchange_failed: 'Slack rejected the install. If this repeats, check the app’s redirect URL configuration.',
  no_bot_token: 'Slack finished without giving Varic a bot, so nothing was connected. Install the app to the workspace, not just for yourself.',
  bad_state: 'That install link was not one Varic made. Click “Add to Slack” here again.',
  missing_code_or_state: 'Slack came back without finishing the install. Click “Add to Slack” here again.',
  no_project: 'What this install was started from is gone. Click “Add to Slack” in Integrations again.',
}

/** The sentence for a return query, or null when it is not one. The code comes off a URL
 *  anyone can write, so it only ever SELECTS a sentence — an unknown one is never echoed. */
export function slackReturnSentence(search: string): string | null {
  const params = new URLSearchParams(search)
  const status = params.get('slack')
  if (!status) return null
  if (status === 'connected') return 'Slack connected · Cloud. Invite @varic to a channel, then mention it there.'
  return SLACK_REASONS[params.get('reason') || ''] || 'Slack didn’t finish connecting — please try again.'
}
