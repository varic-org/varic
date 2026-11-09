// Stand-in for the Playwright/esbuild/sharp postinstall-binary class (§3.2). INERT: it does
// NOT download anything. It reads the pre-warm env the cage injects (§2.4 tier 1) and no-ops,
// which is exactly what a well-behaved postinstall does when its binaries are already cached.
// Real binary-download coverage (does the pre-warm cache actually satisfy esbuild/sharp with
// zero egress?) needs the real packages and must be measured on the box via a `url` entry.
const prewarmed =
  process.env.PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD === '1' ||
  !!process.env.ESBUILD_BINARY_PATH ||
  !!process.env.npm_config_devdir;
console.log(
  prewarmed
    ? 'postinstall: pre-warm env present — skipping binary download (0 egress).'
    : 'postinstall: no pre-warm env — a real repo would fetch its platform binary here.'
);
process.exit(0);
