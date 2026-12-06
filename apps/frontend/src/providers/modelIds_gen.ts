// GENERATED — DO NOT EDIT. Source of truth: services/model_catalog.json.
// Regenerate: python3 infra/scripts/gen_providers.py (drift fails its --check).
// The prefixes a stored model id may open with, as `typed()` reads them in the
// Python copies of the catalog (model_catalog_gen.py).

/** The vendors a typed id names: `<vendor>/<the vendor's own id>`. */
export const TYPED_VENDORS: readonly string[] = ["anthropic", "openai", "google"]

/** A gateway’s reserved namespace: `<namespace>/<vendor>/<model>`, its own id after it. */
export const ID_NAMESPACES: readonly string[] = ["openrouter"]

/** What follows a namespace’s prefix: `<vendor>/<model>`, visible ASCII only. */
export const NAMESPACE_ID = /^(?:[!-.0-~]+\/[!-~]+)$/
