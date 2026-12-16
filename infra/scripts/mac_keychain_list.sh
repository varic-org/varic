#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# mac_keychain_list.sh <add|remove> <keychain> — put a signing keychain on the user's keychain
# search list, or take it off, without losing anyone else's.
#
# The search list is ONE list per user, and `security list-keychains -s` replaces it whole. The
# Mac release runner may run several instances as one user, so two macOS legs sign at the same time:
# a leg that saved the list and later restored that copy would drop the other leg's keychain
# mid-codesign. So every change re-reads the list and edits only its own entry, under one lock
# for that user. `remove` also deletes the keychain (inside the lock: delete-keychain rewrites
# the list too) and prunes entries for signing keychains whose file is gone (a leg that died
# before its cleanup ran).
# Used by desktop-release.yml's macOS legs.
# ──────────────────────────────────────────────────────────────────────────
set -euo pipefail

ACTION="${1:-}"
KEYCHAIN="${2:-}"
case "$ACTION" in add|remove) ;; *) echo "usage: mac_keychain_list.sh <add|remove> <keychain>" >&2; exit 2 ;; esac
[ -n "$KEYCHAIN" ] || { echo "usage: mac_keychain_list.sh <add|remove> <keychain>" >&2; exit 2; }

LOCK="${VARIC_KEYCHAIN_LOCK:-$HOME/.varic-keychain-list.lock}"

# The list as one path per line, quotes and indentation stripped.
current() { security list-keychains -d user | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'; }

edit() {
  local action="$1" keychain="$2" kept=()
  if [ "$action" = remove ]; then
    security delete-keychain "$keychain" 2>/dev/null || true
  fi
  while IFS= read -r k; do
    [ -n "$k" ] || continue
    [ "$k" = "$keychain" ] && continue
    case "$k" in */varic-signing-*) [ -e "$k" ] || continue ;; esac
    kept+=("$k")
  done < <(current)
  if [ "$action" = add ]; then
    security list-keychains -d user -s "$keychain" ${kept[@]+"${kept[@]}"}
  elif [ "${#kept[@]}" -gt 0 ]; then
    security list-keychains -d user -s "${kept[@]}"
  fi
}

if [ "${_VARIC_KEYCHAIN_LOCKED:-}" = 1 ]; then
  edit "$ACTION" "$KEYCHAIN"
else
  # lockf waits (up to 2 minutes) for the other leg's edit; each edit takes well under a second.
  _VARIC_KEYCHAIN_LOCKED=1 exec /usr/bin/lockf -t 120 "$LOCK" /bin/bash "$0" "$ACTION" "$KEYCHAIN"
fi
