# dns-rebind hostile fixture (§4.2 gate check 5)

Proves the allowlist proxy refuses to tunnel to an internal address even when the CONNECT host
is on the allowlist — the DNS-rebind / SSRF class.

- `check_rebind.py` — the inert driver. Hermetic mode (dev laptop) feeds the guard literal
  internal IPs; live mode (`--host`, boot box) uses a poisoned `/etc/hosts` entry.
- `rebind-hosts` — the `/etc/hosts` fragment for live mode. Throwaway; remove after the check.

The real enforcement is `egress_proxy.screen_and_pin()` → `devtools.urlguard.resolve_and_screen`,
which screens every resolved answer against loopback / link-local (169.254.169.254) / RFC1918 /
v4-in-v6 and pins the upstream to the screened IP. This fixture only drives it.

Nothing here connects anywhere or carries a payload. It is safe to run on a dev machine, where
it proves the guard code; the live `/etc/hosts` half is box-only.
