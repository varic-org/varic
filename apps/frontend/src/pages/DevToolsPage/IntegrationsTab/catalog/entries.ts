// THE DATA. Everything a project can connect, and the two fixed identity slots.
//
// Split from the functions next door so the catalog can grow a row without moving the
// rules that read it. `catalog/index.ts` re-exports every name here, so `from './catalog'`
// is still the one address — no call site names this file.
//
// Run: npm test -w apps/frontend  (test/browse_catalog.test.mjs)

/**
 * WHERE DO I FIND THIS? — numbered steps plus the vendor's own page.
 *
 * Written per FIELD, not per vendor, because "where do I find this" is a question about one
 * value and the answer is different for each of them: the repo is a name you already know,
 * the token is a page you have to visit, and the database user is a decision you have to make.
 *
 * EVERY URL HERE HAS BEEN OPENED. The ones first drafted were educated guesses and one of them
 * 404'd — a guide whose link is dead is worse than no guide, because it costs the reader a
 * click to find that out and it makes the next guide unbelievable.
 */
export interface FieldHelp {
  /** Numbered, in the order somebody actually does them. Short enough to read standing up. */
  steps: string[]
  /** The vendor's own page. Always the vendor's, never ours: a doc we host is a doc that goes
   *  stale on a schedule nobody owns. */
  docsUrl: string
  /** What it says on the link. The vendor's name for the page, so the reader recognises where
   *  they are about to land. */
  docsLabel: string
}

export interface Field {
  key: string
  label: string
  secret?: boolean
  /** A tick box, not a text box: its value is 'true' or 'false', and blank reads as ticked. */
  checkbox?: true
  /** One line always shown under the field — what it does, not where to find it. */
  note?: string
  placeholder?: string
  /**
   * OPTIONAL, AND ITS ABSENCE IS THE DESIGN. Release 1 writes guides for the three
   * integrations with a connector behind them — GitHub, Postgres and Claude — plus the
   * by-address form. Every other card renders NO expander at all, which reads as "nothing to
   * say here" rather than as a gap.
   *
   * Careful instructions for connecting something varic cannot yet use are instructions for a
   * dead end. A vendor's guide arrives with the connector that makes that vendor real.
   */
  help?: FieldHelp
}

export interface IdentitySlotDef {
  key: string
  /** The row's name in the product's voice. */
  name: string
  /** Who is asked whether the secret works, in verdict sentences. */
  vendor: string
  /** What this credential buys. One line, shown on the add form; an empty slot's own line
   *  reads "Not connected". */
  blurb: string
  /** The name a row this screen CREATES is given. Fixed, because a slot is not a list
   *  and a name field on a one-of-a-kind record is a question with one right answer. */
  defaultName: string
  /** The empty slot's button. `Add key` unless the door is something else — Slack's is a
   *  one-click install, so it says `Connect`. GitHub's row writes its own labels. */
  addLabel?: string
  /** Cloud fields. A desktop-local Anthropic slot draws none of these — it signs in. */
  fields: Field[]
}

// ── the field lists, written once and shared by a slot and its card ───────────────

/** The two are the SAME list on purpose: the slot and the card must ask for the same thing,
 *  and two lists for GitHub is two places to add a scope to, one of which is missed. */
const GITHUB_FIELDS: Field[] = [
      // Kept, and it is a COPY: `Project.github_repo` is the source of truth on both
      // planes (R177 v2) and this copy is what the workflow builder reads to prefill a
      // repo. It is NOT write-through — nothing propagates it — so `writeConnection`
      // writes the record itself on a GitHub save. Dropping the copy would break the
      // prefill silently; relying on it to reach the record is what broke the check.
      {
        key: 'repo',
        label: 'Default repo',
        placeholder: 'owner/name',
        help: {
          steps: [
            'Open the repository on GitHub.',
            'Copy the two words after github.com/ — the owner and the repository name.',
            'Paste them here as owner/name. Not the whole URL, and not the .git suffix.',
          ],
          docsUrl: 'https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api',
          docsLabel: 'GitHub: authenticating to the REST API',
        },
      },
      {
        key: 'token',
        label: 'Personal access token',
        secret: true,
        placeholder: 'ghp_…',
        help: {
          steps: [
            'Go to GitHub → Settings → Developer settings → Personal access tokens.',
            'A CLASSIC token needs the single `repo` scope. A FINE-GRAINED one needs '
              + 'Contents: Read and write and Pull requests: Read and write, on this '
              + 'repository only.',
            'Give it an expiry you are willing to renew — varic will tell you when the grant '
              + 'ends rather than failing mid-run.',
            'Copy it once. GitHub never shows it again, and neither does varic.',
          ],
          docsUrl: 'https://github.com/settings/tokens',
          docsLabel: 'GitHub: personal access tokens',
        },
      },

]

const ANTHROPIC_FIELDS: Field[] = [
      {
        key: 'api_key',
        label: 'API key',
        secret: true,
        placeholder: 'sk-ant-…',
        help: {
          steps: [
            'Sign in to the Anthropic Console and open Settings → API keys.',
            'Create a key. A key is billed to whichever workspace you make it in, so make it '
              + 'in the one whose budget should pay for this project.',
            'Copy it once — the Console shows the whole key only at creation.',
          ],
          docsUrl: 'https://console.anthropic.com/settings/keys',
          docsLabel: 'Anthropic Console: API keys',
        },
      },

]

const OPENAI_FIELDS: Field[] = [
  { key: 'api_key', label: 'API key', secret: true, placeholder: 'sk-…' },
]

const GEMINI_FIELDS: Field[] = [
  { key: 'api_key', label: 'API key', secret: true },
]

const SLACK_FIELDS: Field[] = [
  { key: 'bot_token', label: 'Bot User OAuth Token', secret: true, placeholder: 'xoxb-…' },
  {
    key: 'approvers',
    label: 'Approvers — Slack user IDs who may run (optional; blank = anyone in channel)',
    placeholder: 'U0XXXXXXX, U0YYYYYYY',
  },
]

/**
 * The five fields every database engine asks for. The guides are Postgres's — their links
 * were opened for Postgres — so an engine with no card of its own gets these fields WITHOUT
 * them (`cardForEngine` strips `help`) until its own guide is written and its links opened:
 * a Postgres manual under a MySQL form sends the reader to the wrong page. The port
 * placeholder is Postgres's; once the catalog has answered, the form shows the chosen
 * engine's `default_port` instead.
 */
const DB_FIELDS: Field[] = [
  {
    key: 'host',
    label: 'Host',
    placeholder: 'db.example.com',
    help: {
      steps: [
        'Point this at a READ REPLICA if you have one. A query step is a query somebody wrote '
          + 'from a description, and a replica is the difference between a slow query and a '
          + 'slow production database.',
        'The host has to be reachable from wherever this project runs — a cloud project '
          + 'cannot reach a database on your laptop, whatever the address says.',
        'Check whether your provider requires the connection to come from an allow-listed '
          + 'address before you save.',
      ],
      docsUrl: 'https://www.postgresql.org/docs/current/libpq-connect.html',
      docsLabel: 'PostgreSQL: connection strings',
    },
  },
  { key: 'port', label: 'Port', placeholder: '5432' },
  { key: 'database', label: 'Database name' },
  {
    key: 'user',
    label: 'User',
    help: {
      steps: [
        'Make a role for varic rather than reusing an application one — you want to be able '
          + 'to revoke this without taking anything else down.',
        'Grant it SELECT and nothing else, on only the schemas a query step should see. varic '
          + 'refuses to run a statement that is not a plain SELECT, but a permission is a '
          + 'guarantee and a refusal is a promise.',
        'CREATE ROLE varic_ro LOGIN PASSWORD \'…\'; then GRANT USAGE and SELECT on the '
          + 'schemas you want reachable.',
      ],
      docsUrl: 'https://www.postgresql.org/docs/current/sql-createrole.html',
      docsLabel: 'PostgreSQL: CREATE ROLE',
    },
  },
  { key: 'password', label: 'Password', secret: true },
]

/**
 * USED BY VARIC — one fixed slot per thing varic acts with, in a fixed order, always
 * rendered. GitHub first: it is the one every project needs, and the one that gets
 * reported. Then Slack. Model accounts (Claude, OpenAI, Gemini, OpenRouter) are not here:
 * they live in Settings → AI providers, which writes the same records every reader resolves.
 *
 * A slot, not a list: there is one of each per project, and the ABSENCE of an add
 * affordance is what says so. Every remaining `acts` card lives here — a card that is not a
 * slot is a card nobody can reach, now that the browse grid is gone.
 */

export const IDENTITY_SLOTS: IdentitySlotDef[] = [
  {
    key: 'github',
    name: 'GitHub',
    vendor: 'GitHub',
    blurb: 'Pushes branches and opens pull requests.',
    defaultName: 'GitHub',
    fields: GITHUB_FIELDS,
  },
  {
    key: 'slack',
    name: 'Slack',
    vendor: 'Slack',
    blurb: 'Posts run results to a channel.',
    defaultName: 'Slack',
    addLabel: 'Connect',
    fields: SLACK_FIELDS,
  },
]

// ── the catalog ───────────────────────────────────────────────────────────────────

// ONLY WHAT THE ENGINES USE. A card is here because a run reads its row: the two
// GitHub/Anthropic identities, the OpenAI and Gemini keys the model catalog dispatches on,
// the Slack workspace varic posts to, and ONE database card — Postgres, the Data door, the
// engine whose guides were written. Every other engine is one file under
// `services/integrations/database/` (R385) that the catalog route serves: the page labels,
// marks and supports its rows from that list (`catalog/index.ts`), and its form is the door's
// with the engine chosen in the select. A card here for it would be the hand edit the
// one-file rule exists to end. Seventeen cards with nothing behind them were cut with the
// browse grid: a card for a vendor no step can use is a form that stores a secret and a row
// that reads "Saved — no check for this one" forever. A vendor comes back with its consumer.
//
// `role` is the CONNECTED list's — Integrations groups what a project already has under the
// thing that uses it (Used by varic / Sources / Data, `groups.ts`) — decided once, here,
// when a vendor is added, by the one question "does varic act with it, or does a step read
// it?".

export interface CatalogEntry {
  /** The card's key, and the `VendorMark` id — one key, so there is no mark lookup table. */
  id: string
  name: string
  /** One line under the form's title — what the THING is, not what the vendor is: the Data
   *  door's form is titled "Add database", so this says what a database here is for. Renders
   *  nowhere else. */
  blurb: string
  /**
   * ONE PER PROJECT. An identity is who varic acts AS, so a second one is not a richer
   * setup, it is an ambiguity about which credential is being spent — the exact question
   * this whole surface exists to answer. Every `acts` card is an identity now: each is a
   * fixed slot under Used by varic, and the writer refuses a second row.
   */
  identity?: true
  /**
   * The backend `IntegrationManifest.id` this card writes, when it differs from `id`.
   *
   * It differs for exactly the database card, and the case is real: both planes ship a
   * single `database` connection whose `engine` field chooses the engine file that runs
   * it. The Postgres card is a preset over that one manifest, and the form's Engine
   * select moves the preset to whichever engine the registry serves.
   */
  writes?: string
  /** Values stamped into `public_config` on create — how two cards share one manifest. */
  preset?: Record<string, string>
  /**
   * WHAT IT IS FOR, on the connected list. `acts` — varic posts, pushes, pays or deploys
   * with it, so the row sits under Used by varic. `reads` — a step reads it, so the row sits
   * under Data. REQUIRED: a card without one is a row this screen cannot place, and `tsc`
   * refusing it is cheaper than a row landing somewhere by fallthrough. A row that carries an
   * ADDRESS is a source before any of this is consulted (`groups.ts`).
   */
  role: 'acts' | 'reads'
  /** Nothing asks the vendor about this key when it is saved (an OpenAI or Gemini key is
   *  stored on the project and first used by a run). Its button says `Save`, never
   *  `Save and check` — the toast and the row already say there is no check. */
  noCheck?: true
  fields: Field[]
}

/**
 * BY ADDRESS — a card id for the rows the Sources door creates, and deliberately NOT in `CATALOG`.
 *
 * A vendor card is a THING YOU CONNECT TO. "Any server, by URL" is a MECHANISM with its own
 * door under Sources. It is still reachable by id, because a row this creates has to find
 * its own label — a `by-address` connection renders `acme logs · logs.acme.com`, its
 * address's host, like any other row.
 */
export const BY_ADDRESS: CatalogEntry = {
  id: 'http',
  name: 'By address',
  blurb: 'A server you give the address of',
  // Never consulted: a row this creates carries an address, and `groups.ts` rule 1 places
  // every such row under Sources before a card's role is read. The field exists only
  // because the type demands one of every card.
  role: 'reads',
  fields: [],
}

/** MongoDB, a server Varic RUNS (`integrations.hosted.mongodb`). Its own integration, never
 *  `database`: chat and agents reach it as a source, and the Databases door offers it. */
const MONGODB_FIELDS: Field[] = [
  {
    key: 'connection_string',
    label: 'Connection string',
    secret: true,
    placeholder: 'mongodb+srv://user:password@cluster0.example.mongodb.net/',
    help: {
      steps: [
        'Make a database user for Varic with the read role only.',
        'A cloud project connects from Varic’s servers — add their address to your Atlas IP '
          + 'access list.',
      ],
      docsUrl: 'https://www.mongodb.com/docs/manual/reference/connection-string/',
      docsLabel: 'MongoDB: connection strings',
    },
  },
  {
    key: 'read_only',
    label: 'Read only',
    checkbox: true,
    note: 'Varic checks the user’s permissions when you save and every time it connects, and '
      + 'refuses a user that can change data.',
  },
]

export const CATALOG: CatalogEntry[] = [
  {
    id: 'github', role: 'acts', name: 'GitHub', identity: true,
    blurb: 'Branches and pull requests', fields: GITHUB_FIELDS,
  },
  {
    id: 'anthropic', role: 'acts', name: 'Claude', identity: true,
    blurb: 'Anthropic models', fields: ANTHROPIC_FIELDS,
  },
  {
    id: 'openai', role: 'acts', name: 'OpenAI', identity: true, noCheck: true,
    blurb: 'OpenAI models', fields: OPENAI_FIELDS,
  },
  {
    id: 'gemini', role: 'acts', name: 'Gemini', identity: true, noCheck: true,
    blurb: 'Google models', fields: GEMINI_FIELDS,
  },
  {
    id: 'slack', role: 'acts', name: 'Slack', identity: true,
    blurb: 'Post run results to a channel', fields: SLACK_FIELDS,
  },
  {
    id: 'postgres', role: 'reads', name: 'Postgres', writes: 'database',
    preset: { engine: 'postgres' },
    blurb: 'A database your steps can query.', fields: DB_FIELDS,
  },
  {
    id: 'mongodb', role: 'reads', name: 'MongoDB', preset: { hosted: 'mongodb' },
    blurb: 'A database your steps can query.', fields: MONGODB_FIELDS,
  },
]
