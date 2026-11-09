#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────
# assert-bundle-arch.sh <varic.app> <arm64|x64> — every Mach-O in the app runs on that arch.
#
# The x64 .dmg is built on an Apple Silicon Mac under Rosetta, where an arm64 binary runs
# perfectly well — so a cached arm64 Python or CLI would pass every check the build makes,
# pass notarization and spctl, and die on the first Intel Mac that opens it. This reads the
# slices instead: `lipo -archs` on every Mach-O file, and any file WITHOUT the target slice
# fails. A universal binary that carries the target (Python universal2 wheels do) passes.
# Run after spctl in each macOS leg (desktop-release.yml) and in release.sh's local build.
# ──────────────────────────────────────────────────────────────────────────
set -euo pipefail

APP="${1:-}"
case "${2:-}" in
  arm64) WANT=arm64 ;;
  x64|x86_64) WANT=x86_64 ;;
  *) echo "usage: assert-bundle-arch.sh <varic.app> <arm64|x64>" >&2; exit 2 ;;
esac
[ -d "$APP" ] || { echo "✗ not an app bundle: $APP" >&2; exit 2; }

# Under Rosetta (the x64 leg) the CI Mac's xcrun-backed `lipo` prints nothing, so run it native.
LIPO=(lipo)
[ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = 1 ] && LIPO=(/usr/bin/arch -arm64 /usr/bin/lipo)

checked=0
bad=()
# `file` in batches is the fast way to find Mach-O among tens of thousands of files.
while IFS= read -r f; do
  checked=$((checked + 1))
  archs="$("${LIPO[@]}" -archs "$f" 2>/dev/null || echo '?')"
  case " $archs " in *" $WANT "*) ;; *) bad+=("$archs  ${f#"$APP"/}") ;; esac
done < <(find "$APP" -type f -exec file --no-pad {} + | grep 'Mach-O' | grep -v '(for architecture' | sed 's/: .*//' | sort -u)

[ "$checked" -gt 0 ] || { echo "✗ no Mach-O files found in $APP — refusing to call that verified" >&2; exit 1; }
if [ "${#bad[@]}" -gt 0 ]; then
  echo "✗ ${#bad[@]} of $checked Mach-O files in $(basename "$APP") lack the $WANT slice:" >&2
  printf '    %s\n' "${bad[@]:0:40}" >&2
  [ "${#bad[@]}" -gt 40 ] && echo "    … and $(( ${#bad[@]} - 40 )) more" >&2
  echo "  A cache or bundle from the other architecture leaked in: FORCE_BUNDLE=1 and rebuild." >&2
  exit 1
fi
echo "==> All $checked Mach-O files carry $WANT."
