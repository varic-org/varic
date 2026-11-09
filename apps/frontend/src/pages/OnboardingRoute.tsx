import { useNavigate, useSearchParams } from 'react-router-dom'
import OnboardingPage from './OnboardingPage'
import { safeNext } from './LoginPage'
import type { Workspace } from '../services/devtoolsService'

/**
 * Route wrapper for OnboardingPage, which deliberately owns no routes of its own —
 * it is reachable both as the post-signup step and from "Create a workspace" in the
 * switcher, and the correct exit differs. Keeping navigation here means the page
 * never has to guess which one it is.
 */
export default function OnboardingRoute() {
  const navigate = useNavigate()
  const [params] = useSearchParams()

  const done = (_ws: Workspace) => {
    // Reuse the login page's return-path check: `next` is attacker-influenceable
    // here for exactly the same reason it is there, and a second, subtly different
    // implementation is how one of them ends up wrong.
    navigate(safeNext(params.get('next'), window.location.origin), { replace: true })
  }

  // ?mode=add is how the workspace switcher opens this to make or join ANOTHER
  // workspace. Without it the page sees an active membership and completes on the
  // spot, bouncing the user back to the projects page they just left.
  const add = params.get('mode') === 'add'
  const step = params.get('step')
  return (
    <OnboardingPage
      onComplete={done}
      mode={add ? 'add' : 'required'}
      initialStep={step === 'create' || step === 'join' ? step : undefined}
      // Only in add mode — the mandatory gate has nowhere to cancel TO.
      onCancel={add ? () => navigate('/devtools', { replace: true }) : undefined}
    />
  )
}
