#!/bin/sh
# Start, stop or reset-failed ONE box-runner unit, and nothing else.
#
#   varic-box-unit <start|stop|reset-failed> <work_id>
#
# Installed root-owned at /opt/varic-box/runner/bin/varic-box-unit; the agent runs it as
# `sudo -n` (sudoers.d-varic-host). sudo-rs (Ubuntu 25.10+) refuses wildcards in sudoers
# arguments, so sudoers grants this file with any arguments and THIS is the gate: exactly two
# arguments, a verb from the list, a positive integer id -- anything else exits before systemctl.
set -eu

[ "$#" -eq 2 ] || { echo "usage: varic-box-unit <start|stop|reset-failed> <work_id>" >&2; exit 2; }
case "$2" in
  ''|0*|*[!0-9]*) echo "varic-box-unit: not a work id: $2" >&2; exit 2 ;;
esac
unit="varic-box-runner@$2.service"
case "$1" in
  start) exec /usr/bin/systemctl start "$unit" ;;
  stop) exec /usr/bin/systemctl stop --no-block "$unit" ;;
  reset-failed) exec /usr/bin/systemctl reset-failed "$unit" ;;
  *) echo "varic-box-unit: not a verb: $1" >&2; exit 2 ;;
esac
