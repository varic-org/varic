// The integrations catalog wire shape — what `integrations.catalog.describe()` serves on BOTH
// planes at GET /api/devtools/projects/{id}/integrations/catalog/. API types, so they stay
// beside their service rather than moving to src/types/ (the connectionService/connectionTypes
// convention).
// mirrors the `Engine` dataclass under services/integrations/database/ (the three fields a
// form needs) and the `Preset` dataclass beside it (whole — every field of it is copy).

/** A database engine this plane can run a `query` / `dest` step against. */
export interface CatalogEngine {
  id: string
  name: string
  default_port: number
}

/** A hosted server offered as a card: facts and copy, nothing that runs. The row a user saves
 *  from it is an ordinary by-address connection — nothing downstream knows a preset existed. */
export interface CatalogPreset {
  id: string
  name: string
  blurb: string
  url: string
  address_help: string
  token_label: string
  token_header: string
  token_prefix: string
  token_help: string
  search: string
  /** How it may be connected, first offered first: 'oauth' (sign in on the vendor's own
   *  page) and/or 'token'. */
  auth_modes: string[]
}

/** An issue tracker Varic reads and creates issues in (`integrations.tracker`). It works
 *  through a connection made from `preset`, or — `needs` 'github' — the GitHub connection. */
export interface CatalogTracker {
  id: string
  name: string
  preset: string
  needs: string
}

export interface IntegrationsCatalog {
  engines: CatalogEngine[]
  presets: CatalogPreset[]
  trackers: CatalogTracker[]
}
