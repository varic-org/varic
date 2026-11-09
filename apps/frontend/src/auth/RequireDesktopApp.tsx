import { Navigate, Outlet } from 'react-router-dom'
import { isDistributionOnlyHost } from '../utils/runnerStatus'

/**
 * The third gate, and the only one that is about the HOST rather than the person.
 *
 * RequireCloudSession asks "is anyone signed in", RequireWorkspace asks "does that person
 * hold one", and this asks "can this host actually operate a project at all". On the cloud
 * web build the answer is no — the projects, their code and their runners live on the machine
 * with the desktop app — so every product route folds into /get-varic instead of rendering
 * cloud surfaces that cannot deliver.
 *
 * IT SITS INSIDE RequireCloudSession ON PURPOSE. The rule is sign in on the web, THEN get
 * sent to the app: a visitor must still be able to reach /login, sign up, verify an
 * email and accept an invitation in a browser. Hoisting this gate above the session gate
 * would replace the login form itself with a download button, and the extension's
 * /extension/connect hand-off — which relies on an unauthenticated visit bouncing through
 * /login and landing back — would have nowhere to bounce to.
 *
 * No loading state: unlike the two gates above it this asks a synchronous host-fact, so there
 * is nothing to await and nothing to flash.
 */
export default function RequireDesktopApp() {
  if (isDistributionOnlyHost()) return <Navigate to="/get-varic" replace />
  return <Outlet />
}
