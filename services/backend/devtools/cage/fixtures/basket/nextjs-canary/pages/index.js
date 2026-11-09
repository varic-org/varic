// Pages-router home — the simplest thing Next.js will render without a backend.
// §4.2 check-7 EROFS canary: `next dev` writes the .next/ build dir in-tree at boot, which
// only works because phase-2 mounts the work volume as an overlay (:O). A regression to a
// read-only (:ro) work mount EROFSs the .next write and this flips to boot_timeout — alert,
// do not ship.
export default function Home() {
  return (
    <main>
      <h1>Next.js canary booted</h1>
      <p>If this renders in the capture, the phase-2 :O overlay is intact.</p>
    </main>
  );
}
