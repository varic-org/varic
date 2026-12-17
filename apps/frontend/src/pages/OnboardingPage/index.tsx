import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { Plus, Users } from '@varic/ui/icons'
import { Badge, Box, Button, Checkbox, Code, Field, Flex, Input, Logo, Span, Text } from '@varic/ui'
import { devtoolsService } from '../../services'
import { SLUG_RE, slugify } from './helpers'
import { extractError, statusOf } from '../../utils/apiError'
import type { WorkspaceHit } from './helpers'
import { Ring, Stepper } from './chrome'
import { ChoiceTile, SuggestionCard } from './tiles'
import { WorkspaceTypeahead } from './WorkspaceTypeahead'

/** Mirrors `WorkspaceOut` in services/backend/devtools/api/__init__.py. */
// One source of truth for these shapes: the service layer owns them. A second local
// copy is how `role: string` and `role: WorkspaceRole` drift into an unassignable pair.
import type { Workspace, WorkspaceSearchResult } from '../../services/devtoolsService'

export type { Workspace, WorkspaceSearchResult as WorkspaceHit }

type Step = 'fork' | 'create' | 'join' | 'pending'

export interface OnboardingPageProps {
  /**
   * Called once the user actually holds an active workspace. Required on purpose: this page
   * owns no routes, so the only correct exit is the one the host wires.
   */
  onComplete: (workspace: Workspace) => void
  /**
   * Real withdrawal of a join request, if the host has one. The backend has no self-withdraw
   * endpoint — `DELETE /workspaces/{id}/members/{user_id}/` is admin-gated, so a requester
   * cannot call it about themselves. Without this prop Cancel is a local retreat, and the
   * screen says so instead of pretending.
   */
  onCancelRequest?: (workspace: Workspace) => Promise<void>
  /**
   * 'required' — the post-sign-up gate. Someone who already holds a workspace has
   * nothing to decide, so we complete immediately rather than showing a fork.
   * 'add' — reached deliberately from the workspace switcher to make or join
   * ANOTHER one. Here an existing workspace is the normal case, so short-circuiting
   * on it bounces the user straight back to the page they just left.
   */
  mode?: 'required' | 'add'
  /** Which side of the fork to open on, when the host already knows. */
  initialStep?: 'create' | 'join'
  /**
   * Leave without doing anything. Required in 'add' mode and absent in 'required':
   * someone adding a second workspace arrived voluntarily and must be able to change
   * their mind, while the post-sign-up gate has nowhere to send them — there is no
   * signed-in surface to go back to until they hold a workspace.
   */
  onCancel?: () => void
}

export default function OnboardingPage({
  onComplete, onCancelRequest, mode = 'required', initialStep, onCancel,
}: OnboardingPageProps) {
  const [step, setStep] = useState<Step>(initialStep ?? 'fork')
  const [booting, setBooting] = useState(true)
  const [suggestions, setSuggestions] = useState<WorkspaceHit[]>([])
  const [pending, setPending] = useState<Workspace | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [slugEdited, setSlugEdited] = useState(false)
  // Off by default, matching the server's own safe default. Discoverability is also refused
  // outright on a public email domain, so an eager default would look like a setting that
  // silently did nothing.
  const [discoverable, setDiscoverable] = useState(false)
  const [creating, setCreating] = useState(false)
  const [slugError, setSlugError] = useState<string | null>(null)

  const completeRef = useRef(onComplete)
  useEffect(() => { completeRef.current = onComplete }, [onComplete])

  const derivedSlug = useMemo(() => slugify(name), [name])
  const effectiveSlug = slugEdited ? slug : derivedSlug

  useEffect(() => {
    let alive = true
    // Two independent reads, neither allowed to block the other: memberships resume a request
    // made before a reload, suggestions offer the domain matches. An empty suggestions list is
    // the normal answer for an unverified address, not a failure — so both swallow errors and
    // this screen still works.
    const memberships = devtoolsService.listWorkspaces().catch(() => [] as Workspace[])
    const suggested = devtoolsService.workspaceSuggestions().catch(() => [] as WorkspaceHit[])
    void Promise.all([memberships, suggested]).then(([rows, hits]) => {
      if (!alive) return
      setSuggestions(hits)
      const active = rows.find(row => row.status === 'active')
      // Only the mandatory gate treats an existing workspace as "nothing to do".
      if (active && mode === 'required') {
        // Stay on the loading shell: the host is navigating away, and flashing the
        // create-or-join fork at someone who already has a workspace is a lie.
        completeRef.current(active)
        return
      }
      const requested = rows.find(row => row.status === 'requested')
      if (requested) { setPending(requested); setStep('pending') }
      setBooting(false)
    })
    return () => { alive = false }
    // Mount-only apart from `mode`, which decides whether an existing workspace ends
    // this screen. `onComplete` arrives through a ref so an inline callback from the
    // host cannot re-trigger the boot reads on every render.
  }, [mode])

  const requestJoin = useCallback(async (row: WorkspaceHit) => {
    setBusyId(row.id)
    setError(null)
    try {
      setPending(await devtoolsService.requestWorkspaceJoin(row.id))
      setStep('pending')
    } catch (err) {
      // 409 means the membership is already ACTIVE — usually an invite accepted elsewhere.
      // Re-read and leave, rather than reporting "you are already a member" to someone
      // stranded on the onboarding screen.
      if (statusOf(err) === 409) {
        const rows = await devtoolsService.listWorkspaces().catch(() => [] as Workspace[])
        const active = rows.find(candidate => candidate.status === 'active')
        if (active) { completeRef.current(active); return }
      }
      setError(extractError(err, "Couldn't send that request. Try again."))
    } finally {
      setBusyId(null)
    }
  }, [])

  const createWorkspace = async () => {
    const trimmed = name.trim()
    setError(null); setSlugError(null)
    if (!trimmed) {
      setError('Give your workspace a name.')
      return
    }
    if (!SLUG_RE.test(effectiveSlug)) {
      setSlugError('3–40 characters: lowercase letters, numbers and hyphens, starting and ending with a letter or number.')
      return
    }
    setCreating(true)
    try {
      completeRef.current(await devtoolsService.createWorkspace(trimmed, discoverable, effectiveSlug))
    } catch (err) {
      const message = extractError(err, "Couldn't create that workspace. Try again.")
      // A 409 is unambiguously the address, so it belongs on that field. Everything else goes
      // to the form-level line rather than being guessed at from the server's wording.
      if (statusOf(err) === 409) setSlugError(message)
      else setError(message)
    } finally {
      setCreating(false)
    }
  }

  const cancelRequest = async () => {
    if (!pending) return
    setBusyId(pending.id)
    setError(null)
    try {
      if (onCancelRequest) await onCancelRequest(pending)
    } catch (err) {
      setError(extractError(err, "Couldn't cancel that request."))
      setBusyId(null)
      return
    }
    setPending(null)
    setStep('fork')
    setBusyId(null)
  }

  const submitOnEnter = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    void createWorkspace()
  }

  const goTo = (next: Step) => {
    setStep(next)
    setError(null)
    setSlugError(null)
  }

  let content: ReactNode = null

  if (booting) {
    content = (
      <Flex role="status" aria-live="polite" align="center" justify="center" gap="10px" py="44px">
        <Ring />
        <Text textStyle="bodySmall" color="fg.muted">Checking your workspaces…</Text>
      </Flex>
    )
  } else if (step === 'fork') {
    content = (
      <>
        <Text textStyle="h2" mb="4px">Pick a workspace</Text>
        <Text textStyle="bodySmall" color="fg.muted" mb="18px">
          Projects, repos and runs all live inside a workspace. You need one before you can build anything.
        </Text>
        {suggestions.length > 0 && (
          <SuggestionCard rows={suggestions} busyId={busyId} onRequest={row => void requestJoin(row)} />
        )}
        <Flex gap="12px" direction={{ base: 'column', sm: 'row' }} align="stretch">
          <ChoiceTile
            icon={<Plus size={16} aria-hidden="true" />}
            title="Create a workspace" body="For a new team. You'll be the owner."
            onClick={() => goTo('create')}
          />
          <ChoiceTile
            icon={<Users size={16} aria-hidden="true" />}
            title="Join a workspace" body="Your team already has one. Ask to be let in."
            onClick={() => goTo('join')}
          />
        </Flex>
      </>
    )
  } else if (step === 'create') {
    content = (
      <>
        <Text textStyle="h3" mb="4px">Create a workspace</Text>
        <Text textStyle="bodySmall" color="fg.muted" mb="18px">
          You'll be the owner. Inviting your team comes next.
        </Text>

        <Field label="Workspace name" mb="16px">
          <Input
            value={name} onKeyDown={submitOnEnter} placeholder="Acme Design" autoFocus
            onChange={event => { setName(event.target.value); setSlugError(null) }}
          />
        </Field>

        <Field
          label="Workspace address" mb="18px" invalid={!!slugError} errorText={slugError}
          helperText="Derived from the name — edit it if you'd rather have something shorter."
        >
          <Flex align="stretch">
            <Flex
              align="center" flexShrink={0} px="10px" bg="bg.subtle"
              border="1px solid" borderColor="border.default" borderRightWidth="0"
              borderTopLeftRadius="6px" borderBottomLeftRadius="6px"
            >
              <Span textStyle="codeSmall" color="fg.muted">varic.ai/</Span>
            </Flex>
            <Input
              value={effectiveSlug} onKeyDown={submitOnEnter} placeholder="acme-design"
              onChange={event => {
                // Clearing the field re-links it to the name. Otherwise the first keystroke
                // here strands an empty address that only a reload undoes.
                setSlugEdited(event.target.value.trim() !== '')
                setSlug(event.target.value)
                setSlugError(null)
              }}
              borderTopLeftRadius="0" borderBottomLeftRadius="0" flex="1" minW="0"
              spellCheck={false} autoCapitalize="off" autoComplete="off"
            />
          </Flex>
        </Field>

        <Checkbox checked={discoverable} onChange={setDiscoverable} mb="20px">
          <Span display="block">
            <Span display="block" textStyle="bodySmall" color="fg.default">
              Let people with an email on my domain find this workspace and request to join
            </Span>
            <Span display="block" textStyle="caption" color="fg.muted" mt="2px">
              Your domain has to be verified first. Until it is, nobody outside the workspace is shown it and it stays
              invite-only.
            </Span>
          </Span>
        </Checkbox>

        <Flex gap="14px" align="center" wrap="wrap">
          <Button
            onClick={() => void createWorkspace()} loading={creating}
            loadingText="Creating…" disabled={!name.trim()}
          >
            Create workspace
          </Button>
          <Button variant="link" onClick={() => goTo('join')}>Join an existing one instead</Button>
        </Flex>
      </>
    )
  } else if (step === 'join') {
    content = (
      <>
        <WorkspaceTypeahead
          busyId={busyId}
          onRequest={row => void requestJoin(row)}
          onCreateInstead={() => goTo('create')}
        />
        <Flex mt="18px">
          <Button variant="link" onClick={() => goTo('create')}>Create a workspace instead</Button>
        </Flex>
      </>
    )
  } else if (step === 'pending' && pending) {
    content = (
      <>
        <Flex align="center" gap="10px" mb="6px" wrap="wrap">
          <Text textStyle="h3">Waiting on {pending.name}</Text>
          <Badge tone="warning">Awaiting approval</Badge>
        </Flex>
        <Text textStyle="bodySmall" color="fg.muted" mb="18px">
          Your request is with the admins of{' '}
          <Code textStyle="codeSmall" color="fg.muted">varic.ai/{pending.slug}</Code>. You're in as soon as one of them
          approves — there's nothing else to do here.
        </Text>
        <Flex gap="14px" align="center" wrap="wrap">
          <Button variant="outline" loading={busyId === pending.id} onClick={() => void cancelRequest()}>
            Cancel request
          </Button>
          <Button variant="link" onClick={() => goTo('join')}>Join a different workspace</Button>
          <Button variant="link" onClick={() => goTo('create')}>Create your own instead</Button>
        </Flex>
        {!onCancelRequest && (
          <Text textStyle="caption" color="fg.muted" mt="12px">
            Cancelling clears this screen only. varic can't withdraw a request yet, so an admin of {pending.name} can
            still approve it.
          </Text>
        )}
      </>
    )
  }

  return (
    <Flex minH="100vh" justify="center" align={{ base: 'flex-start', md: 'center' }} bg="bg.canvas" px="16px" py="40px">
      <Box
        w="100%" maxW="520px" bg="bg.surface" border="1px solid" borderColor="border.default"
        borderRadius="10px" p={{ base: '20px', md: '28px' }}
      >
        <Flex justify="center" mb="22px"><Logo height={26} /></Flex>
        {/* The stepper narrates SIGN-UP (Account → Workspace → Invite). Someone adding
            a second workspace finished that long ago, so showing it here claims a
            journey they are not on. */}
        {mode === 'required' && <Stepper />}
        {content}
        {error && (
          <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="14px">{error}</Text>
        )}
        {/* While a request waits the exit reads "Done", not "Cancel": beside "Cancel request" a
            bare Cancel would read as withdrawing it, and leaving keeps the request. Without an exit
            here the desktop app's cloud view had no way back to the app. */}
        {mode === 'add' && onCancel && (
          <Flex justify="center" mt="18px" pt="16px" borderTop="1px solid" borderColor="border.subtle">
            <Button variant="plain" onClick={onCancel} color="fg.default" textStyle="bodySmall"
              _hover={{ textDecoration: 'underline' }}>
              {step === 'pending' ? 'Done' : 'Cancel'}
            </Button>
          </Flex>
        )}
      </Box>
    </Flex>
  )
}
