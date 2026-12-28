# Security policy

## Reporting a vulnerability

**Report privately, through GitHub Security Advisories** — open the repository's
**Security** tab and choose **Report a vulnerability**. That opens a private thread with
the maintainers; nothing is public until an advisory is published.

Do not open a public issue, a pull request, or a discussion for a suspected
vulnerability. There is no email address for security reports — the advisory thread is
the only channel, and it is the one the maintainers watch.

A useful report contains: what you did, what happened, why it is a security problem, and
the smallest reproduction you can manage. A proof of concept against your **own** local
stack is welcome. Do not test against `varic.ai`, `uat.varic.ai`, or any host you do not
own.

## What to expect

This is a small project, so these are commitments we can actually keep rather than
enterprise-sounding ones we cannot:

| | |
|---|---|
| Acknowledgement | within **5 business days** |
| First assessment (in scope? severity? reproducible?) | within **14 days** |
| Fix or a dated plan | within **90 days** of the assessment for anything confirmed |
| Disclosure | coordinated — an advisory is published with the fix, and you are credited unless you ask not to be |

If a report goes quiet for longer than that, it is an oversight, not a decision — say so
in the thread.

There is no bug bounty. We have no money for one and would rather say that than imply
otherwise.

## Supported versions

**Only the latest release is supported.** Fixes land on the default branch and ship in the
next release, for the server, its workers and the desktop app together. There are no
maintained release branches and no backports. If you run an older version, the remediation is
to update.

## Scope

This project provisions runner boxes and **executes model-authored code in a sandbox**
(`services/backend/devtools/cage/` — rootless Podman, a two-phase network policy, and a
scrubbed environment whitelist). That makes the following squarely in scope, and they are
the reports we most want:

- **Sandbox escape** — anything that lets code running inside the cage reach the host,
  another tenant's checkout, or the host network. This includes the phase-1 egress
  allowlist proxy (`cage/egress_proxy.py`), the phase-2 `--network=none` boot, the
  container hardening flags, and the copy-out path.
- **Credential handling** — provider API keys, sealed local keys, runner tokens, SSH
  material, or `.env` values leaking into a container, a log line, a prompt, a captured
  artifact, a stored run record, or an API response. `cage/scrubbed_env.py` exists
  precisely to prevent this; holes in it are in scope.
- **Runner and provisioning** — anything in the runner job lifecycle (job claim,
  heartbeat, completion) that lets one project's job act on another's repository or
  credentials, or that lets a job escalate on the runner box.
- **Tenant isolation** in the backend API — cross-workspace or cross-project reads and
  writes, missing membership checks, IDOR on any `/api/` route.
- **Authentication and session handling**, including the desktop app's sign-in and the
  deep-link/token-minting path between the web app and the desktop app.
- **Supply chain** in what we ship — a compromised pinned CLI or a bundled artifact in a
  desktop release.

## Out of scope

- **Anything that requires the attacker to already have maintainer access** — a
  maintainer can already merge code, run agents, and read secrets. "A maintainer could do
  X" is the trust model, not a vulnerability.
- Likewise, anything requiring an attacker to already control the machine running a local
  or desktop install, or to already hold a valid provider API key the victim supplied.
- **Self-inflicted configuration** on a self-hosted deployment — running with
  `DEBUG=True`, a default or empty `DJANGO_SECRET_KEY`, a publicly exposed Postgres or
  Redis port, or the sample values from `.env.example` in production. If a default in the
  repo *encourages* the mistake, that part is in scope and worth reporting.
- The cage's own deliberate capabilities: model-authored code is *expected* to run
  arbitrary commands inside the sandbox and to reach the phase-1 allowlist. The bug is
  reaching past those boundaries, not using them.
- Vulnerabilities in third-party dependencies with no demonstrated exploit path through
  this codebase. Report those upstream; open a normal issue here for the version bump.
- Missing hardening headers, rate limits, or scanner output with no described impact.
- Social engineering, physical access, and denial of service by volume.
