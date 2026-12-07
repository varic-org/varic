// Update pressed (the header button, the "this app is behind" strip): install the downloaded
// update — the app quits and comes back on the new version — or, on a shell older than this
// page, open the download page.
export function updateApp(): void {
  if (window.varic?.installShellUpdate) void window.varic.installShellUpdate()
  else void window.varic?.openDownloadPage?.()
}
