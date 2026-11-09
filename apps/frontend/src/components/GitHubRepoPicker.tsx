// The repository picker — the field that replaces the free-text `owner/repository` box.
//
// Cross-page shared (`components/`, not either page's tree) because both surfaces that pick
// a repo are the same field: the create wizard's Repository step and Integrations' "Change
// repositories…". Two copies would be two answers to "what does a row look like", and the
// one in the wizard is the one seen first.
//
// `SearchSelect` and not a hand-rolled list: it owns the listbox/option roles, roving focus,
// `aria-activedescendant` and — the reason it exists at all — working inside a modal, whose
// `overflow: hidden` clips an ordinary popover. The wizard is a modal.
//
// THE CALLER DECIDES WHETHER TO RENDER THIS AT ALL. A pending grant must HIDE the field, not
// disable it: an empty picker reads as "you have no repositories", which is the one thing the
// pending state exists not to say.
import { Badge, Box, SearchSelect } from '@varic/ui'
import { GitBranch } from '@varic/ui/icons'
import type { GitHubRepo } from '../services/githubTypes'
import { repoOptions } from '../utils/githubRepos'

export interface GitHubRepoPickerProps {
  repos: GitHubRepo[]
  /** `owner/name`, or '' for nothing chosen. */
  value: string
  onChange: (fullName: string) => void
  disabled?: boolean
  /** Accessible name when this is not wrapped in a `<Field>`. */
  'aria-label'?: string
}

export function GitHubRepoPicker({
  repos, value, onChange, disabled, 'aria-label': ariaLabel,
}: GitHubRepoPickerProps) {
  // ONE LINE PER ROW: the name, and a marker for the one thing about a repo that is not in
  // its name. The repo's `description` was a second line here until the real picker made
  // the cost obvious: the name is enough. `Private` stays
  // because it is a STATE, not prose: it says which of two repos called `api` this is.
  const items = repoOptions(repos).map(o => ({
    value: o.value,
    label: o.label,
    endLabel: o.private ? <Badge tone="neutral">Private</Badge> : undefined,
  }))

  return (
    // FULL WIDTH, and it has to be said: a `Field` lays its children out from the start edge,
    // so the picker shrank to its placeholder (about 220px, cutting "Search your repositories…"
    // short) beside inputs that fill the column. An `owner/repository` name needs the room.
    <Box w="100%">
      <SearchSelect
        items={items}
        value={value}
        onValueChange={onChange}
        // Says what to DO. "Repository" would only name the thing the label already names.
        placeholder="Search your repositories…"
        emptyText="No repositories match"
        // Repos are refs, so the field and the list render them alike.
        face="mono"
        list="tall"
        icon={<GitBranch size={14} />}
        disabled={disabled}
        aria-label={ariaLabel}
      />
    </Box>
  )
}
