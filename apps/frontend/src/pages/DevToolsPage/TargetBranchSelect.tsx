import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { SearchSelect, Text, Box } from '@varic/ui'
import type { SearchSelectItem } from '@varic/ui'
import { GitBranch } from '@varic/ui/icons'
import { colors } from '../../design-system'
import { devtoolsService } from '../../services'

export interface TargetBranchSelectProps {
  projectId: number
  value: string
  // Called with the chosen branch; also called once on load to seed the picker (see `seed`).
  onChange: (branch: string) => void
  // FB-27/FB-30: the same picker serves two questions now, so the label is a prop. 'TARGET
  // BRANCH' (what the stream ships into) and 'YOUR BRANCH' (the branch it works on) must never
  // read the same, or the two controls in one dialog are indistinguishable.
  label?: string
  // Branches to hide. Used to keep the target branch out of the work-branch list: picking the
  // same ref for both is refused server-side, so it should not be offerable.
  exclude?: string[]
  // What to preselect once branches load. 'default' = the project default branch (FB-3's
  // behaviour, unchanged). 'none' = nothing, forcing a deliberate pick — a work-branch picker
  // that silently defaulted to the default branch would seed the one combination the server
  // refuses.
  seed?: 'default' | 'none'
  // FB-27/FB-30: when two of these sit in one dialog, a shared glyph makes them read as the same
  // question asked twice. The icon names the ROLE of the ref — the branch you work on, the branch
  // a PR opens into, the branch a stream ships into — so the pair is distinguishable at a glance,
  // before reading either label.
  icon?: ReactNode
}

// FB-3: lazily fetch the repo's branches and let the user pick a stream's target branch.
// FB-27/FB-30: also serves the work-branch pick, via `label`/`exclude`/`seed`.
// Immutable after creation, so this is creation-only.
//
// Uses `SearchSelect` rather than a native <select>: a real repo has dozens to hundreds of
// refs, and scrolling an OS dropdown to find `feat/checkout-rework` is the whole problem.
// Branch names are set in mono — the tail is the distinguishing part, and a ref should read
// the same in the field as in the list.
export function TargetBranchSelect({
  projectId, value, onChange, label = 'TARGET BRANCH', exclude, seed = 'default',
  icon = <GitBranch size={14} />,
}: TargetBranchSelectProps) {
  const [branches, setBranches] = useState<string[]>([])
  const [defaultBranch, setDefaultBranch] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  // Text typed into the field that named no branch, and was therefore not chosen.
  const [unmatched, setUnmatched] = useState('')

  useEffect(() => {
    let alive = true
    devtoolsService.getBranches(projectId)
      .then(res => {
        if (!alive) return
        setBranches(res.branches)
        setDefaultBranch(res.default_branch)
        if (seed === 'default') onChange(res.default_branch)
      })
      .catch(() => { if (alive) setError(true) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [projectId])

  const items = useMemo<SearchSelectItem[]>(
    () => branches
      .filter(b => !(exclude || []).includes(b))
      // `default` rides as a trailing note rather than being appended to the name: baked into
      // the label it would also have to match while filtering, so typing `main` against
      // "main (default)" is fine but the reverse — a ref genuinely called `x (default)` —
      // becomes unsearchable. The note also keeps the value byte-identical to the ref.
      .map(b => ({ value: b, label: b, endLabel: b === defaultBranch ? 'default' : undefined })),
    [branches, exclude, defaultBranch],
  )

  return (
    <Box>
      <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color={colors.muted} mb="4px">
        {label}
      </Text>
      {loading && <Text fontSize="12.5px" color={colors.muted}>Loading branches…</Text>}
      {error && (
        <Text fontSize="12.5px" color={colors.muted}>
          Couldn&rsquo;t load branches — will use the default branch.
        </Text>
      )}
      {!loading && !error && (
        <SearchSelect
          items={items}
          value={value}
          onValueChange={onChange}
          icon={icon}
          face="mono"
          placeholder="Search branches…"
          emptyText="No branch matches that."
          aria-label={label.toLowerCase()}
          name={label.toLowerCase().replace(/\s+/g, '-')}
          invalid={!!unmatched}
          onUnmatched={setUnmatched}
        />
      )}
      {unmatched && (
        <Text fontSize="11px" color="danger.solid" mt="4px" lineHeight="1.45" role="alert">
          No branch is called &ldquo;{unmatched}&rdquo;, so it wasn&rsquo;t chosen
          {value ? <> &mdash; this is still set to <Text as="span" fontFamily="mono" fontSize="11px">{value}</Text></> : null}.
          Pick a branch from the list.
        </Text>
      )}
    </Box>
  )
}
