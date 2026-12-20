import { Navigate, Routes, Route, useLocation } from 'react-router-dom'
import DevToolsPage from './pages/DevToolsPage'
import LoginPage from './pages/LoginPage'
import DebugDrawer from './pages/DebugPage/DebugDrawer'
import FeedbackWidget from './FeedbackWidget'
import { TrialBanner } from './components/TrialBanner'
import { DebugDrawerProvider } from './design-system/components/DebugDrawerContext'
import SignupPage from './pages/SignupPage'
import VerifyEmailPage from './pages/VerifyEmailPage'
import OnboardingRoute from './pages/OnboardingRoute'
import NewWorkspacePage from './pages/NewWorkspacePage'
import MenuPage, { MENU_PAGE_PATH } from './components/WorkspaceSwitcher/MenuPage'
import TeamNudge from './components/TeamNudge'
import { settingsRedirect } from './pages/DevToolsPage/tabs'
import InvitePage from './pages/InvitePage'
import ExtensionConnectPage from './pages/ExtensionConnectPage'
import GetVaricPage from './pages/GetVaricPage'
import OpenInAppPage from './pages/OpenInAppPage'
import ServerDownloadPage from './pages/ServerDownloadPage'
import GitHubAppPage from './pages/GitHubAppPage'
import GitHubFinishPage from './pages/GitHubFinishPage'
import GitHubReturnPage from './pages/GitHubReturnPage'
import SignInFinishPage from './pages/SignInFinishPage'
import SignInReturnPage from './pages/SignInReturnPage'
import { CloudSessionProvider } from './auth/CloudSessionContext'
import RequireCloudSession from './auth/RequireCloudSession'
import RequireWorkspace from './auth/RequireWorkspace'
import RequireDesktopApp from './auth/RequireDesktopApp'
import { isWebOperatorHost } from './utils/runnerStatus'
import plugin from '@plugin'

// Teams & account is a tab of the shell now; an old /settings link lands on it.
function SettingsRedirect() {
  return <Navigate to={settingsRedirect(useLocation().search)} replace />
}

export default function App() {
  const { pathname } = useLocation()
  if (pathname === MENU_PAGE_PATH && window.varic?.workspaceMenuDone) return <MenuPage />
  return (
    <CloudSessionProvider>
      <DebugDrawerProvider>
        <Routes>
          {/* The landing is the workspace: /devtools, which opens AI Chat. */}
          <Route path="/" element={<Navigate to="/devtools" replace />} />
          {/* Three gates, nested, asking narrower questions inward. The session gate
              answers "is anyone signed in"; the desktop gate answers "can this host
              operate a project at all"; the workspace gate answers "does that person
              hold one". /onboarding sits inside the desktop gate but outside the
              workspace one — it needs a session and a real app, but it is the very
              screen you reach for when you have no workspace, so putting it inside
              RequireWorkspace would redirect it to itself. */}
          <Route element={<RequireCloudSession />}>
            {/* Under RequireCloudSession on purpose: an unauthenticated visit bounces to
                /login?next=… and lands back here, which is exactly the flow the extension
                wants — it opens this URL and the human signs in normally on the way. */}
            <Route path="/extension/connect" element={<ExtensionConnectPage />} />
            {/* The same trick, for a GitHub callback that arrived in a signed-out SYSTEM
                browser (Connect GitHub from the app's cloud view): the gate bounces it through
                /login?next=… with the query intact, and the page then takes the callback
                again. OUTSIDE RequireDesktopApp — this browser is by definition not the app. */}
            <Route path="/github/finish" element={<GitHubFinishPage />} />
            {/* The same detour for a connection's sign-in (the callback's `resumed=1`). */}
            <Route path="/sign-in/finish" element={<SignInFinishPage />} />
            {/* The end of the web flow. Signed in, nothing left to operate here. */}
            {/* A self-hosted (web-operator) build has nothing to hand out: the app IS here. */}
            <Route
              path="/get-varic"
              element={isWebOperatorHost() ? <Navigate to="/devtools" replace /> : <GetVaricPage />}
            />
            {/* Everything below OPERATES a project, so none of it can work on the cloud
                web build — the third gate folds it all into /get-varic there and is a
                pass-through everywhere else (the desktop app, and any browser its
                backend is serving). /onboarding is inside it: creating a workspace
                is the first step of using the app, so it belongs with the app. */}
            <Route element={<RequireDesktopApp />}>
              <Route path="/onboarding" element={<OnboardingRoute />} />
              <Route element={<RequireWorkspace />}>
                <Route element={<TeamNudge />}>
                  <Route path="/devtools/projects" element={<DevToolsPage />} />
                  <Route path="/devtools" element={<DevToolsPage />} />
                </Route>
                <Route path="/settings" element={<SettingsRedirect />} />
                <Route path="/workspaces/new" element={<NewWorkspacePage />} />
                {/* A plugin's routes (src/plugin/types.ts). None without a plugin:
                    `@plugin` is the stub and this renders nothing. */}
                {plugin.routes.map((r) => (
                  <Route key={r.path} path={r.path} element={r.element} />
                ))}
              </Route>
            </Route>
          </Route>
          {/* The desktop hand-off, and deliberately outside EVERY gate. It carries no
              account data, and a link that made you sign in before it would try to open
              the app you already have is a hop for nothing — the app does its own auth on
              arrival. Outside RequireDesktopApp too: on a host that IS the app it
              redirects straight to the destination instead of firing a scheme at itself. */}
          <Route path="/open" element={<OpenInAppPage />} />
          {/* This server's own download page, for the same reason: handed to people with
              neither an account nor the app. */}
          <Route path="/download" element={<ServerDownloadPage />} />
          {/* Where that flow's REFUSAL is read, and outside every gate for the same reason
              /open is: the reader may be signed out, or signed in as the wrong account, and
              any gate in front of this is a redirect that drops the reason. */}
          <Route path="/github/return" element={<GitHubReturnPage />} />
          {/* GitHub's answer on its way to the app, which is signed in: no gate, no sign-in. */}
          <Route path="/github/app" element={<GitHubAppPage />} />
          {/* The invite link's own join page, outside every gate: it reaches people with no
              session and often no account, and signs them in itself (R77 exception). */}
          <Route path="/invite/:token" element={<InvitePage />} />
          {/* A connection's sign-in, finished in the system browser: outside every gate too. */}
          <Route path="/sign-in/return" element={<SignInReturnPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/signup" element={<SignupPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="*" element={<Navigate to="/devtools" replace />} />
        </Routes>
        <DebugDrawer />
        <FeedbackWidget />
        <TrialBanner />
      </DebugDrawerProvider>
    </CloudSessionProvider>
  )
}
