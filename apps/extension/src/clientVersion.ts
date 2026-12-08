// The extension build identity. Mirrors `manifest.json`'s "version"; build.mjs fails the
// build if the two drift. This is `schema.client` in the packet — informational, used for
// per-build workarounds only. It is NOT `schema.envelope`, which drives behavior.
export const CLIENT_VERSION = '1.0.3'
