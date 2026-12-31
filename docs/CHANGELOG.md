---
status: live
summary: What each release changed for people who run a server, use the desktop app or build on the code — one entry per version, newest first, collected under Unreleased as changes merge and named in the release PR.
---

# Changelog

One version number covers the server, its worker boxes and the desktop app (`VERSION`;
`GET /api/version/` answers it). The Chrome extension carries its own number and is listed only
when it changed. A pull request that changes what people see adds its line under
**Unreleased**. The release PR, the last commit of a version, moves that entry under the
version's number and the day's date; it needs a summary line and at least one bullet.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Sections: Added, Changed,
Fixed, Removed, Security.

## Unreleased

## 3.0.1 — 2026-12-31

Agents that know who is asking, posts to Slack and Teams, and workstreams that get their settings

### Added
- Agents can post their result to a Slack or Teams channel from any run, set in the agent's
  Posts to.
- Everyone who asks an agent from Slack or Teams without a Varic account is recorded as one
  person. Admins see them under Teams & account, Outside people, and can link each to a member.
- Workspace Settings, Privacy, chooses whether agents answer anyone in Slack and Teams or only
  Varic members. Anyone is the default. Privacy moved there from Teams & account.
- Workstreams get the variables saved in Settings, Environment. On a Local project, the
  project's git-ignored `.env` files are copied into the workstream too, and never saved in a
  step or pushed.
- Databases are checked when you save them. An optional tick box requires a verified encrypted
  connection to Postgres or MySQL.
- Gemini Helium in every model picker, beside Gemini 4 Hydrogen, which stays Gemini's default.

### Changed
- A run uses the access of the person who asked. A run nobody asked uses the access of the
  person who built the agent. A source you cannot use shows "You don't have access to this
  source" in the agent's settings.
- When a source the asker cannot use was needed, the agent says so naming only its kind, such as
  a database, and to ask a workspace admin.
- The Agents page lists your agents above the ready-made ones, with each agent's last 7 days and
  one icon per kind of start.
- "Always allow" on an ssh command covers only read-only commands on that server. Every other
  ssh command asks each time.
- Claude Opus 5.6 and Sonnet 5.6 replace Opus 5.5 and Sonnet 5.5 in every model picker, at the
  same price. Saved choices of the old two move to the new ones. Sonnet's default reasoning level
  is now Medium.

### Fixed
- My model connects to servers, such as an Amazon Bedrock gateway, that refuse a key sent twice
  or answer a route they do not serve.
- Run it now stays after an agent's first run, and skips a schedule just switched off.
- A new agent's name is saved when its Name box loses focus.
- Cached input on Gemini 4 Neon, Gemini 4 Hydrogen and Gemini 3.8 Flash is priced at Google's cached
  rate, not the full one. Gemini 3.8 Flash is priced at its new, doubled rate from January 1, 2027.
- AI Chat's cost counts input the provider read from its cache at the cached rate, for OpenAI and
  Gemini on an API key.
- Gemini calls on an API key count the model's thinking as output, as Google bills it.
- Gemini 4 costs include Google's cache-write charge from January 12, 2027. Google does not report
  how much it wrote, so the figure is an estimate that can be slightly high.
- The pull request a workstream opens names its linked ticket in the description, not only in
  the title.
- A new workstream opens on the project's model, an OpenRouter model or a typed model ID included.
  It asked for one to be chosen first.

### Security
- Each sandboxed agent run has its own network and cannot reach the machine it runs on.

## 3.0.0 — 2026-12-26

Workstreams built by chatting, agents in Microsoft Teams, and tickets and the runner removed

**Before you update a server:** this release permanently deletes tickets and their runs,
workstreams that were built from tickets, lessons, Knowledge entries, built-in workflows and
workflows started from Slack. Copy out anything you want to keep first. `varic update` takes a
backup before it changes the database, and `varic rollback` puts that backup back; everything
written after the update is then lost. Update the server before the desktop app: a 2.x app
cannot open a 3.0.0 server, and a 3.0.0 app cannot open a 2.x server. Then reinstall each
worker from its Reinstall command.

### Added
- Build a workstream by chatting. Each reply that changes files is saved as a step you can review
  or revert, and Ship opens a pull request or moves your local branch. You choose whether risky
  steps ask first.
- Agents answer in Microsoft Teams. Connect your own Teams bot in Integrations, in a Cloud
  workspace. Agents answer mentions and direct messages in the thread, can follow a channel
  without a mention, and read files sent in a direct message. A ready-made Teams helper is
  included.
- Limit a connection to chosen people and agents. Everyone else cannot use it, and answers built
  from it are hidden from them. Cloud workspaces only.
- A ready-made PR reviewer agent comments on each pull request.
- Agents can start when a label is added to a pull request, or when a review is asked of the
  account the workspace acts as.
- Owners and admins see each agent's usage by person, Slack included. Showing Slack members'
  email needs the optional `users:read.email` permission and a reinstall of the Slack app.

### Changed
- Each project and workspace has one model, which replaces the harness. Every picker opens on it,
  and any other model can still be picked anywhere. Your current choice is carried over.
- A project's rules are one text of up to 6,000 characters. Every coding turn reads it. The
  scanned and personal rulebooks are joined into it on update; a longer result is kept in full,
  and must be shortened the next time you save it.
- Chrome extension builds run on an Extension builder agent, which opens the pull request.
  Extension 1.0.8.
- A project starts with no workflows, and every workflow can be edited and deleted.
- Stopping a workflow run also stops the model call it is waiting on.

### Fixed
- Old server images are removed after an update on Docker's containerd image store. They filled
  the disk.
- Workspace AI Chat opens on the workspace's chat when you leave a project whose chat list is
  still loading.
- The full GitHub repository list scrolls in its own box, and stays readable when you hover it.

### Removed
- Tickets, the ticket board and the runner. The public ticket and runner API routes and runner
  tokens are gone with them.
- AI Chat's Plan, Review and Extract.
- Lessons, the Knowledge section and harnesses.
- Slack in workflows. Slack mentions and messages start agents only.
- The coding step in workflows, and the steps that create a Varic ticket or wait for one.

### Security
- An agent that tries to open Varic's own private files on a worker is refused, and agents are
  told not to describe the server they run on.

## 2.0.1 — 2026-12-22

Pull requests opened as Varic, and GitHub set up once per workspace

**Before you update a server:** to have pull requests opened as Varic, set `GITHUB_APP_ID`
and `GITHUB_APP_PRIVATE_KEY` for its GitHub App in the server's settings, give the App the
permissions Pull requests: write and Contents: read, and restart the server. Without any one
of these, pull requests keep opening under the connected person's name.

### Added
- Varic can open pull requests and comment as its GitHub App. Each one names who asked for
  the work. One switch in workspace settings turns this on for every project, and shows an
  example of both choices. While no project uses GitHub yet, the switch says so and links to
  Connect GitHub.

### Changed
- GitHub is set up once per workspace, in Integrations, with the GitHub App or a token. Projects
  only pick a repository. Admins connect and disconnect it; members see its state. Setting it up
  per project, and My GitHub, are gone. On update, a connection made for one project becomes its
  workspace's, unless the workspace already has one.
- Connect GitHub from the desktop app finishes in the app. The browser no longer asks you to
  sign in to Varic after GitHub. Older apps keep the sign-in step.
- The project's Reviews setting is gone. Whose name is on pull requests is chosen once, in
  workspace settings.
- Every Download Varic link goes to varic.ai/download. Installed apps get this without an update.
- Dependencies are updated, among them Electron and Pillow.

### Fixed
- Reviews and fix attempts are no longer stopped at 3 minutes on Gemini, OpenRouter or your
  own server. A review that goes silent for 15 minutes is still ended.
- The Changes view shows the lines changed on Cloud projects. It said there were none.
- A finished ticket that was not reviewed says where the work is: pull request, branch only,
  not delivered, or waiting for the run to finish.
- Create via AI works on OpenRouter and on typed model names.
- Workers fetch branches with the project's GitHub token, not their own login.
- A Mac update that cannot install in place says to drag the app to Applications before the app
  closes. It closed and nothing reopened.
- Workspace AI Chat no longer shows a project's chats after you switch to it from a project
  whose chat list was still loading.

## 2.0.0 — 2026-12-20

Local or Cloud chosen once per workspace, and agents created by chatting with AI

**Before you update a server:** count and delete its projects marked to run on a
computer (`docs/RUNNER_SETUP.md`, "Before a server takes 2.0.0"). After the update they can
no longer be told from team projects, and their agents would spend the team's key. `varic
update` lists them and stops, changing nothing, until they are deleted. Update the
server before the desktop app: a 1.x app cannot open a 2.0.0 server.

### Added
- Create an agent by chatting with AI. The chat fills in the agent's setup form, and triggers it
  adds stay off until you choose Save and start.
- Slack triggers can start on posts from other apps, such as Sentry or PagerDuty. Each trigger
  starts at most 20 runs an hour from them.
- A Slack agent can work quietly, or start a new chat for each message. It can also ask in the
  thread and go on from the reply.

### Changed
- Where work runs is chosen once, per workspace. A local workspace lives on this computer
  and needs no account; a cloud workspace lives on a Varic server. Projects no longer pick
  local or cloud.
- The header says Local or Cloud beside the workspace's name, and so do the workspace menu and
  Settings.
- The desktop app reopens the workspace you used last, Local or Cloud.
- After you accept an invite, "Open varic" opens the app on the cloud workspace you joined.
- Signing in to a cloud workspace from the app has a Back button, and so does the step that
  makes your first one. It returns to the page you came from.
- The workspace menu in the desktop app is the same in a local and a cloud workspace, and lists
  both by name. The server is never sent the names of this computer's workspaces.
- AI Chat opens first, with or without projects. With no AI connected it starts with the one
  step that is missing.
- A cloud workspace is named before the account is made, and sign-up makes that one workspace.
- A local workspace invites you to bring your team: a page at first launch, a line under the
  header and five reminders over the next weeks. "Never show again" turns them off, and a
  cloud workspace ends them.
- Lists show the open workspace's projects, agents and triggers only, on both kinds.
- Every personal workspace starts with a General agent.
- Work always lands on the workstream's own branch. The `VARIC_BASE_BRANCH` setting is gone.
- Stop on an agent says "Stopping…" until the run ends.

### Fixed
- A Slack connection that drops is replaced within about a minute.
- Naming Varic in a channel an agent only watches now gets an answer.
- Repo setup can start services that lock memory, such as Elasticsearch, on a Linux worker.

### Removed
- The per-project local/cloud choice and its chips, and the team pass (desktop runs on a
  team's keys).
- The desktop app no longer reads its old per-server data: projects, agents and chats made
  before 2.0.0 on this computer are not shown.

## 1.0.22 — 2026-12-18

Repo setup that finishes on its own, current model lists and cleaner Slack replies

### Added
- Work installs pre-commit for repositories whose git hooks run it. A box without it gets a
  pinned, checksum-verified copy, so the AI's commits pass the repo's hooks.

### Changed
- Repo setup finishes on its own once verified. With no question open it saves the project's
  template and closes; it turns green only when every web frontend it found has loaded.
- The setup box is sized from the worker's memory and the last run's peak. Dropped or cut-short
  model answers are retried, and prompts are cached on OpenRouter.
- Model lists carry each vendor's current models. Saved choices move to the same-tier successor,
  and the defaults are Claude Opus 5.5, GPT-6.2 Sol and Gemini 4 Hydrogen.
- Slack replies no longer name the agent. Data comes as files, tables as tables.
- A server update removes older releases' images before it checks the disk. It keeps the
  running release and the one before it, so rollback still works; each release used to leave
  2–3 GB behind.
- Production releases are faster on slow networks.

### Fixed
- Setup no longer hits the spend cap by mistake. Spend is the real spend.
- Sysbox starts on Ubuntu 25.04 and later. A new setup clears its project's leftover setup
  boxes.
- A template saves on a full disk: the project's old templates are deleted first. A build
  killed for memory is reported as that.

## 1.0.21 — 2026-12-17

Setup in a fresh, isolated box, update offers in the desktop app, and tickets done only on a real commit

### Added
- Project setup runs in a fresh, isolated box with Docker. A verified setup is saved as the
  project's template, so later setups start from it; the worker install adds what it needs.
- The desktop app notices a server update while it is open. A strip under a cloud project
  offers Update and restart, Download or Later, and nothing installs until you press it.
- Desktop Home offers Create or Join a workspace when you are signed in to a server.

### Changed
- A ticket is marked done only when its change is really committed. An empty or refused commit
  blocks the ticket, and a blocked ticket's commit is taken off the branch.
- Work runs the repository's own git hooks. A hook rejection goes back to the AI to fix.
- Config changes no longer block a ticket. The note lists the config files and suppression
  comments the change touched.

### Fixed
- Public server images list desktop downloads again. The build now fails when it has no
  downloads address.

## 1.0.20 — 2026-12-17

Jira tickets with no setup, Extract tickets beside Send, and AI Chat loading skeletons

### Added
- A connected Jira creates tickets with no extra setup. Varic detects the issue tracker the
  workspace uses.
- Extract tickets sits beside Send in workstream chat. It turns the conversation into tickets in
  one click.

### Changed
- Branches & PRs settings save to the server from the desktop app. Every device sees the same
  settings.
- AI Chat shows skeletons while it loads chats and messages. The page no longer flashes empty.

## 1.0.19 — 2026-12-16

Hosted MongoDB, CubeAPM from your own network, and in-place updates on macOS

### Added
- Varic can run MongoDB's MCP server for you. A hosted MongoDB connection is read-only, and
  Varic enforces that, not the prompt.
- CubeAPM connects from your own network. Save checks that the endpoint answers before it
  stores the connection.

### Changed
- Updating the desktop app on macOS replaces it in place and reopens it.
- Setup fits its requests to the model's context window on any provider.
- A project whose only Claude connection is an API key runs on that key.
- A self-hosted server detects its public IP when `VARIC_PUBLIC_IP` is unset.
- docs.varic.ai is open to search engines and AI crawlers, with one description everywhere.

### Fixed
- The upgrade that moves harness defaults to the team runs as its own migration step, so a
  server applies it cleanly.

## 1.0.18 — 2026-12-16

Everything in 1.0.17, which never reached production

### Fixed
- 1.0.18 ships the 1.0.17 changes listed below. 1.0.17 was published but never released to
  servers or the public app, so they go straight from 1.0.16 to 1.0.18.

## 1.0.17 — 2026-12-16

Ticket keys in branch and PR names, database connections behind the allowlist, MariaDB, and Electron 45

### Added
- Branch and pull request names can carry the ticket key. Naming now lives in the workspace's
  Branches & PRs settings, where `{ticket}` puts a Jira Cloud, Linear or GitHub Issues key in
  the name, with a live preview. A workspace can require a ticket key before a run starts; chat,
  Slack, workflows and agents all honour it, and Varic's own ids stay out of PR text.
- The MySQL database engine works on MariaDB as well as MySQL, timeouts included.

### Changed
- The desktop app runs on Electron 45 and needs macOS 13 or later. An older Mac is not offered
  the update.

### Security
- Database integrations follow the private-network allowlist. A database host is checked like
  any other address and reached at the address that was checked; lists, sockets and names that
  do not resolve are refused. About warns when a worker's allowlist differs from the server's.

## 1.0.16 — 2026-12-15

Everything in 1.0.15, which a failed release step kept from shipping

### Fixed
- 1.0.16 ships the 1.0.15 changes listed below. A release step stopped before 1.0.15 reached
  any server or app, so servers and apps go straight from 1.0.14 to 1.0.16.

## 1.0.15 — 2026-12-15

A public app that asks for your server, private hosts your server may reach, and setup that keeps going while it makes progress

### Added
- The public desktop app asks for your Varic server on first launch. Type its address; Varic
  checks it is a Varic server, asks you to confirm, and restarts connected to it. It has no
  server of its own.
- A self-hosted server can reach the private hosts its operator allows. List CIDRs or IPs in
  `VARIC_PRIVATE_ALLOW` (`/etc/varic/varic.env`, and a worker's `host.env`) to let chat, agents,
  setup and sign-in reach tools on your company network, such as an internal MCP server, a QA
  database or a model server. Loopback, link-local and the server's own networks stay refused
  whatever the list says.
- Workspace owners and admins see that allowlist in About, with the servers' public IPs to give
  IT, and a warning on any plain-http address.

### Changed
- The server images are built and signed by github.com/varic-org/varic from the release's tag,
  so anyone can check where an image came from (`infra/scripts/selfhost/verify_images.sh`).
- A release ships a tested build as the plain version, from the same commit it was tested on.
- The public app's updates and downloads come from app.varic.ai. It serves release files only
  and is not indexed by search engines; varic.ai/desktop keeps serving older apps.
- Setup keeps going while it makes progress. Only failed commands count against its limit; it
  stops after 20 minutes with no new step succeeding, or 60 minutes in all, and always says what
  to do next.
- A bigger icon in the dock, and a browser tab icon that reads on dark tabs.

### Fixed
- A sandboxed agent gets the project's linked GitHub repository even when it already has a
  scratch folder, and switching a project to another repository keeps its scratch files.

### Security
- A server never treats a project as running on this computer, so a model server on a private
  address follows the operator's allowlist even if a project's record says otherwise.

## 1.0.14 — 2026-12-14

A new Agents tab, web search in AI Chat and agents, and chat that fits the model's context

### Added
- AI Chat and agents can search the web and read pages. Searches run on the server's own
  SearXNG, with no paid service or key; private and internal addresses are always refused. For
  agents it is the new Web switch, off by default and needing Internet access.
- A context ring beside the chat's model picker. It shows how much of the model's window the
  conversation uses, when it will be compressed, and offers Compress now.
- A trigger for when something happens on GitHub. Pick the event and repo, then paste the URL
  into the repo's webhook settings.
- Slack agents read the whole thread they are asked in, and the files shared there.

### Changed
- The Agents tab is redesigned. Home lists every agent with its last outcome, the past week and
  what needs you; each agent opens on its activity, with settings changed in place beside it.
- Each agent's recent runs say who started them and how they ended. Skills show how often they
  were used and their size.
- Chat compression is sized to the model picked for each turn. Large-window models keep far more
  word for word; switching to a bigger model restores the full history when it fits, and a
  "too long" reply compresses and retries once instead of telling you to start over.
- Setup runs inside the repo's own Docker image on a cloud box, when the repo declares one. It
  asks once per project, and falls back to the usual setup with one sentence if it fails.
- Setup puts the code where the repo's compose file expects it, so container paths in the repo
  work as written.
- A server update runs three database migrations before the new code serves, and adds a SearXNG
  service with no published port.

### Fixed
- OpenRouter costs are recorded for agents and tickets that run on pi. They showed $0 before;
  chat, workflows and the reviewer now record what OpenRouter billed too.
- Docker builds from a Windows checkout no longer fail on shell scripts with Windows line endings.
- A model server's error page in an AI test report is one plain line, not the raw page.

## 1.0.13 — 2026-12-13

Agents that can ask your sources and browse the web, and setup that uses the box's memory

### Added
- Agents can ask the project's connected sources, such as Sentry. Each agent has a Sources card:
  tick a source and choose Read only or Read and write; every change asks a person first.
- Agents can use a web browser. Turn on Browser for an agent that runs in a sandbox, and Varic
  installs Playwright and Chromium on its worker; a failed install tries again when you save.

### Fixed
- Setup uses the box's memory instead of a fixed 4 GB. A project whose services need more no
  longer ends blocked, and when memory does run out setup says what to do.

## 1.0.12 — 2026-12-12

Setup that keeps a project's own build folder and asks less in Auto

### Fixed
- Setup on a cloud box keeps every file the repo tracks. Source in a folder named `build`,
  `dist` or `target` was left out of setup's copy, so the agent asked you to restore a file
  that was in the repo all along.
- Auto mode no longer asks before a command runs with its temp folder or home folder moved into
  the project. Settings that change how a program runs, such as a preload library, still ask.

## 1.0.11 — 2026-12-11

Connect MCP servers by signing in, push a branch under a name your repo accepts, and work kept when a box runs out of memory

### Added
- MCP servers that support sign-in connect with a browser sign-in instead of a pasted token.
  Sentry is the first: pick it, press Connect, approve in Sentry, and Varic renews access on
  its own. A token is still offered, and any MCP server that supports OAuth sign-in works the
  same way. A self-hosted server needs `PUBLIC_APP_URL` set to its public address for the
  sign-in to come back to it.
- A push your Git host refuses can go out under a different name. The board shows the host's
  own reason and offers Push under a different name beside Retry; an owner can save the
  pattern for future Workstreams.

### Changed
- In a cloud project the live-log button stays in the bar, greyed out, and says why.
  Long workspace and project names no longer push the bar's icons off screen.
- The "varic in Slack" workflow is retired in favour of the Slack helper agent. It is no
  longer added to projects and an existing one no longer answers mentions; workflows you
  built on Slack mentions keep working.

### Fixed
- A box that runs out of memory says so and keeps the work. A build or test check killed for
  memory is skipped with a note instead of failing the ticket, the branch and its commits are
  kept, and the box installer now sizes the memory cap from the machine's RAM
  (`VARIC_BOX_MEMORY_MAX` overrides it).

## 1.0.10 — 2026-12-11

Setup that keeps going when a big install fills its temp space, invite links with their own join page, and the extension from the Chrome Web Store

### Added
- An invite link opens its own join page. The invited email is filled in and locked; the person
  sets a password, or enters their existing one, and lands in the team.
- The Chrome extension installs from the Chrome Web Store. Every place Varic offers the
  extension now opens the store listing; the server's own test build is still offered below it.

### Changed
- Setup asks before it gives up. When the way forward needs you (a yes, a setting for one
  command, more space, a file), the agent offers it as a choice instead of ending "blocked".
- Setup asks about a setting for one command instead of refusing it. A command run with, for
  example, a different temporary folder is a card saying what is set and that nothing is saved;
  saving such a setting is still refused.

### Fixed
- Cloud setup no longer runs out of temporary space on big installs. Temporary files and pip's
  and uv's caches are kept on the project's own disk, not a 1 GB in-memory folder.
- Revoking an invite frees the address: it can be invited again at once.

## 1.0.9 — 2026-12-11

Slack in one place for Cloud and This computer, and change your password from Teams & account

### Added
- Slack is set up in one place, Integrations › Slack, with two connections. **Cloud** is for your
  team and always on; **This computer** is only you, while the desktop app is open. Each kind of
  agent uses its own connection, and a cloud connection no longer depends on anyone's laptop.
- Your own Slack app takes about 3 minutes: copy Varic's manifest, paste it in Slack, install,
  and paste two tokens. It works on any server with no public Slack URL; Add to Slack stays.
- Change your password from Teams & account. Other sessions are signed out; this one stays.

### Changed
- The bot answers in any channel it is in. Allowed channels is gone: invite the bot to a channel
  to use it there.
- Agents › Connections shows both Slack connections, read-only; changes are made in Integrations.
- Varic shows your Slack bot's real name, such as `@varic-local`, everywhere it tells you to
  invite or mention it.
- A server runs a new `slack-socket` service that listens to Slack. `varic update` starts it and
  waits for it to be healthy.

### Fixed
- A just-saved Slack connection reads "Connecting…" instead of a red "Not listening".
- In the desktop app, the Slack helper template lists the bot's channels for an agent that runs
  on this computer.
- Setup accepts a repository's real default branch when the repository has more than 300
  branches.
- A password made only of spaces is refused.

## 1.0.8 — 2026-12-10

Setup that runs any repo its own way and signs in, a Mac installer that works on any Mac, and Teams in the left rail

### Added
- Setup installs the language versions a repository declares before it starts. It reads files
  such as `.python-version`, `.nvmrc`, `.tool-versions`, `go.mod` and `.ruby-version`, installs
  those versions for the run, and says by name which one it could not get.
- Setup signs in to the app it started when the app has a sign-in. It makes a test login the way
  the repository's own docs describe, signs in through the app's form or its API, and when the
  app refuses, it shows the app's own message. Apps with no sign-in skip this step.
- A message typed while setup runs a command gets an answer within seconds, from the same model,
  without stopping the command.
- AI Chat on the desktop app can read the team's cloud projects as sources.

### Changed
- Setup runs a repository the way the repository runs itself: its own compose services, start
  scripts and ports, moving a port only when something else holds it.
- Setup runs on the repository's real default branch and asks once to confirm it.
- Code the agent rewrites is asked about once. A no covers every rewrite of the same code; a yes
  covers exactly the text you saw.
- Teams & account moved to the left rail, above Settings, and opens in place.

### Fixed
- Setup no longer ends a turn with no verdict. When the agent stops after doing work without
  reporting a result, it is asked once to finish with the runbook and a checked result.
- Typing "finish the setup" no longer stops setup partway through.
- The last words of setup's final message are always shown.
- The Mac terminal installer installs on any Mac and leaves no disk image mounted. The
  uninstaller removes your data and its Keychain key together, or keeps both.

## 1.0.7 — 2026-12-09

Other projects as chat sources, email through any SMTP provider, and new chats listed at once

### Added
- AI Chat can read your other projects' code. The Sources picker has a Projects section listing
  the workspace's other projects with code, off by default; a ticked project is read from
  Varic's own copy of it, not through GitHub, and the line under the answer names each project
  read.
- Email can go through any SMTP provider, not only Resend. Set `EMAIL_HOST` and its
  `EMAIL_*` companions; when `RESEND_API_KEY` is also set, Resend still wins, so existing
  servers are unchanged. On an existing install, run `varic update`, then add the `EMAIL_*`
  lines to `/etc/varic/varic.env`.

### Changed
- A chat answer can make up to 100 source calls instead of 40. Calls a source never answered
  (rate-limited, timed out, server offline or busy) no longer count, and five such failures in a
  row end the search with an answer that says so.

### Fixed
- A new chat appears in the chat history as soon as it is sent. It used to appear only when
  its answer finished, everywhere except projects running on this computer.

## 1.0.6 — 2026-12-08

Live setup status, a setup model picker, every AI vendor on every server, and the extension chooses its server

### Added
- Setup shows what it is doing while it runs. The dock carries one status line with the
  current command and how long it has run, steps done and failed, and time left; asking
  "status?" during setup is answered at once, without waiting for the running command.
- Setup has its own model picker. "Project's AI" keeps today's behaviour; picking a model
  runs exactly that model. The choice is saved per project and cannot change while a run is
  working.
- The Chrome extension can work with any Varic server. A new install asks for the server's
  address on first use; the server row under the panel header changes or disconnects it. An
  administrator can set the server for everyone through Chrome policy.

### Changed
- Every AI provider is available on every server. OpenRouter and any provider added later
  run in AI Chat and agent steps on a server, not only in the desktop app; there is no
  setting to switch one on.
- A message sent while setup runs is treated as a question to answer or a change to make,
  not an order to act on at once.
- No extension build points at a server any more: local, test and production builds all
  start unconnected. Extension 1.0.3.

### Fixed
- Installing a worker no longer ends with a false "cannot start a container" failure when
  its first container check races the agent's own.
- Dependency updates.

## 1.0.5 — 2026-12-07

Update installs the desktop app, outdated workers are flagged, and `varic uninstall`

### Added
- Update in the desktop app installs the new version. The app downloads and verifies it in
  the background; on Windows and a Linux AppImage Update installs and restarts, on macOS it
  opens the disk image to drag into Applications. Anything that cannot install opens the
  download page. Takes effect from the next release onward.
- Every page says when a worker runs another release than its server. Admins get Open Workers
  to reinstall it; others are told to ask a workspace admin.
- The desktop app says when it is older than its server and offers Update.
- `sudo varic uninstall` removes a self-hosted server from a machine. It writes a final backup
  first and removes nothing if the backup fails; `--keep-data` keeps the data.

### Changed
- The desktop app, tray and Chrome extension icons are a white tile with the indigo mark.
  The Chrome extension is now 1.0.2.

### Fixed
- The server installer pulls the public images past an expired registry token and when it
  runs with no home folder set, so `varic update` no longer fails on either.

## 1.0.4 — 2026-12-06

OpenRouter as an AI provider, team harnesses and GitHub in AI Chat

### Added
- OpenRouter is a full AI provider. Connect it in Settings › AI providers, then pick an
  OpenRouter model anywhere a model is chosen: one OpenRouter row where you type a model name or
  ID, live matches from OpenRouter's list, and the models your workspace already used. Its turns
  show no dollar cost yet. On a Varic server, AI Chat and workflow agent steps on OpenRouter stay
  off until a recorded run there; tickets, agents and setup work everywhere.
- Team harnesses: a harness made on the workspace is shared with every member and can be the
  workspace default.
- AI Chat can read your connected GitHub repositories (read-only). In the desktop app the
  workspace's GitHub from Integrations is read through the Varic server, and its token never
  reaches the computer.

### Fixed
- A self-hosted worker's runner environment now carries everything the model layer reaches for
  (`httpx`, `mcp`, `anthropic`), so the rulebook scan and every HTTP model call on a box work;
  it had `requests` alone and the scan died with "No module named 'httpx'". The bundle check
  now resolves third-party imports too, lazy ones included.
- A project's harness (which models run its tickets) can be changed in project Settings ›
  Harness, as the wizard promised; before, nothing offered it after the wizard.
- In the desktop app, connected providers stay connected after the computer sleeps; the chat
  keeps the model you picked across tabs and restarts; create project offers OpenRouter.
- A provider's error sent inside a successful reply now shows as that provider's error, not an
  empty answer.
- Pages you land on (sign-in, installer, docs) carry the indigo brand and logo.


## 1.0.3 — 2026-11-30

### Fixed
- AI Chat on a trial server (plain HTTP) answers again. The browser removes `crypto.randomUUID`
  outside a secure context, so sending a message threw before any request left and the
  composer said "working" forever; attaching a file had the same hole.
- The trial banner no longer covers the rail's Workers and Settings buttons: it sits in the
  header's empty middle.
- The installer installs cosign (pinned, checksum verified) when the host has none, so the
  image signatures are actually checked instead of warned about on every fresh Ubuntu.
- A first install on a machine that still holds an earlier install's database volume stops
  with the volume's name and the two ways out, instead of a bare Python traceback at migrate.
- The installer no longer asks for a registry token: the images are public, so it pulls them
  straight away and asks for a token only if a pull is refused (a private copy of the images).

### Changed
- varic.ai's web server block no longer hardcodes a "coming soon" page: it serves the public
  website's own rules and pages when they are present, and keeps the desktop update feed and
  the worker channel exactly as they were. A server you host yourself is not affected.
- CI is a quick-checks workflow (lint, types, builds, unit tests) on every pull request; the real-stack gate runs on the contributor's machine and its last line is
  pasted into the PR. `preflight.sh` now ends with that line: `preflight: PASS <commit> <time>`.

## 1.0.2 — 2026-11-28

Desktop builds for all five platforms published 2026-11-29.

### Added
- **Agents: pick the folder a desktop agent works in.** An agent with no project can work in its
  own folder, in a folder you choose on this computer, or in a project. The choice shows on the
  agent with *Change folder* and *Open folder*. A cloud server refuses a picked folder.
- **Agents: look for work on a schedule.** Off, hourly, every four hours, daily at a time, or a
  custom cron (at most once an hour). The form shows the next check times. A check missed while
  the box was down runs once.

### Changed
- **A server update or install fails and rolls back unless every background worker is up.**
  Each worker must answer its own ping and the scheduler must stay running; otherwise the update
  stops, prints the worker's last log lines, and the previous release and its database backup
  come back. The 1.0.0 outage below would have been caught at install time.

### Fixed
- Agents: a schedule in the hour that happens twice at the end of daylight-saving time fired
  every minute; a repeating schedule lost an hour. Times now compare on the real clock.
- Agents: a one-time schedule was deleted when its run never started; it now stays, disabled,
  until it ran or its check decided.
- Agents: a proactive check that found nothing, while a message waited in the agent's chat, left
  that message stuck. The waiting turn now runs.

## 1.0.1 — 2026-11-28

Server only; no desktop build. If your server runs 1.0.0, update.

### Fixed
- **Background workers did not start on 1.0.0 servers.** The task queue library refused the
  pinned Redis client, so every worker crash-looped while the health check stayed green: web
  pages and the API answered, but nothing that runs in the background (agent turns, scheduled
  checks, cleanups) happened. The client is pinned to a compatible version.

## 1.0.0 — 2026-11-10

The first 1.x release. The server, its boxes and the desktop app move to one shared version
number (the previous line was 0.2.x on the server and desktop, 0.4.x on the extension; the
extension becomes 1.0.0 too).

### Added
- **Self-hosting from prebuilt, signed images.** `curl -fsSL https://get.varic.ai | sudo sh`
  installs or updates a server from images pinned by digest for that version; nothing is built
  on your machine. Updates keep the previous release and a database backup and roll back on a
  failed health check. See `docs/SELF_HOSTING.md`.
- **Desktop app for five platforms:** macOS (Apple Silicon and Intel), Windows x64, Linux x64
  and arm64, all at the server's version; installed apps are told when a newer one exists.

### Changed
- **Licence: AGPL-3.0-only**, with a Contributor Licence Agreement signed once, on your first
  pull request, by replying to the bot. `LICENSE`, `docs/CLA.md`.
- The desktop app pins the browser-automation runtime at a version whose Linux arm64 build
  works (the newer one needed a library the image does not ship).

### Security
- Every change published here passes a secret scan and a hostname scan first.
