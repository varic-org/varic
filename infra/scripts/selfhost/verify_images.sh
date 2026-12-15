#!/usr/bin/env bash
# verify_images.sh <version>: refuse ghcr.io/varic-org/varic-{backend,renderer,web}:<x.y.z>
# unless each carries a keyless cosign signature made by varic-org/varic's server-images.yml at
# the release tag v<x.y.z> (GitHub OIDC, Fulcio certificate, Rekor entry). Exit 0 = all three
# verified, or cosign is not installed (a loud warning, nothing checked); anything else = do not
# use the images.
#
# The packages are public, so cosign needs no login for them. A private copy
# still can be checked: an existing `docker login ghcr.io` is used as is, or VARIC_REGISTRY_USER +
# VARIC_REGISTRY_TOKEN (a token with read:packages) go into a throwaway DOCKER_CONFIG, never onto
# the command line.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

version="${1:-}"
[ -n "$version" ] || die "usage: verify_images.sh <version>"

names='varic-backend varic-renderer varic-web'
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "not a version: $version"
identity="^https://github\\.com/varic-org/varic/\\.github/workflows/server-images\\.yml@refs/tags/v${version//./\\.}\$"
signer="varic-org/varic server-images.yml at v$version"
ISSUER='https://token.actions.githubusercontent.com'
COSIGN_MIN=3 # server-images.yml signs with cosign 3: signatures are OCI referrers v2 cannot find

if ! command -v cosign >/dev/null 2>&1; then
  warn "cosign is not installed: the server images' signatures were NOT checked.
  Install it (https://docs.sigstore.dev/cosign/system_config/installation/) to have every
  image proven to come from varic's release workflow before it runs."
  exit 0
fi

major="$(cosign version 2>/dev/null | sed -n 's/^GitVersion:[[:space:]]*v\{0,1\}\([0-9][0-9]*\)\..*/\1/p' | head -n1)"
[ "${major:-0}" -ge "$COSIGN_MIN" ] \
  || die "cosign ${major:-?}.x cannot read these signatures: install cosign $COSIGN_MIN or newer"

if [ -n "${VARIC_REGISTRY_TOKEN:-}" ]; then
  [ -n "${VARIC_REGISTRY_USER:-}" ] || die "VARIC_REGISTRY_TOKEN is set without VARIC_REGISTRY_USER"
  DOCKER_CONFIG="$(mktemp -d "${TMPDIR:-/tmp}/varic-cosign.XXXXXX")"
  export DOCKER_CONFIG
  trap 'rm -rf "$DOCKER_CONFIG"' EXIT
  ( umask 077
    printf '{"auths":{"ghcr.io":{"auth":"%s"}}}\n' \
      "$(printf '%s:%s' "$VARIC_REGISTRY_USER" "$VARIC_REGISTRY_TOKEN" | base64 | tr -d '\n')" \
      >"$DOCKER_CONFIG/config.json" )
fi

for name in $names; do
  ref="ghcr.io/varic-org/$name:$version"
  say "verify $ref"
  cosign verify \
    --certificate-identity-regexp "$identity" \
    --certificate-oidc-issuer "$ISSUER" \
    "$ref" >/dev/null \
    || die "$ref: no valid signature from varic's release workflow. Do not run it.
  (Private packages: \`docker login ghcr.io\` first, or set VARIC_REGISTRY_USER + VARIC_REGISTRY_TOKEN.)"
done
say "all three images signed by $signer"
