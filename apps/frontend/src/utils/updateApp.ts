// Update pressed (the header button, the "this app is behind" strip): install the downloaded
// update — the app quits and comes back on the new version — or, on a shell older than this
// page, open the download page. Settles when the shell has answered.
export function updateApp(): Promise<unknown> {
  if (window.varic?.installShellUpdate) return window.varic.installShellUpdate()
  return Promise.resolve(window.varic?.openDownloadPage?.())
}
