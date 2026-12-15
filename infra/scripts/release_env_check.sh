#!/usr/bin/env bash
# A release.yml job that touches a lane's box, feed or secrets checks first that its GitHub
# environment holds every value it names, and fails closed naming the missing one:
#
#   release_env_check.sh SSH_HOST SSH_KNOWN_HOSTS ... [FEED_HOSTS]   (values in the env, + LANE)
#
# Naming FEED_HOSTS also checks that the lane's FEED is on a host this environment's box serves:
# a feed var pointing at another box would publish (and health-check) the wrong server's files.
set -euo pipefail
for v in "$@"; do
  [ -n "${!v:-}" ] || { echo "::error::the GitHub environment '$LANE' has no $v — lane=$LANE is not set up (docs/RUNNER_SETUP.md, \"Releases from GitHub Actions\")"; exit 1; }
done
case " $* " in
  *" FEED_HOSTS "*)
    host="${FEED#*://}"; host="${host%%/*}"
    case " $FEED_HOSTS " in
      *" $host "*) ;;
      *) echo "::error::the $LANE feed $FEED is on $host, which the '$LANE' environment's box does not serve (vars.FEED_HOSTS: $FEED_HOSTS)"; exit 1 ;;
    esac ;;
esac
