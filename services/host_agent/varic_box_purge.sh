#!/bin/sh
# Remove ONE repository's code from the box runner's own directory. A move's purge half.
#
#   varic-box-purge <slug>        # <slug> = the runner's clone dir name, `owner-repo`
#
# Installed root-owned at /opt/varic-box/runner/bin/varic-box-purge. The agent runs it as
# `sudo -n -u varic-runner` (sudoers.d-varic-host grants exactly that, one argument), because
# the runner's clones belong to varic-runner (700) and the agent is varic-host. It runs as the
# RUNNER USER, never root, so the worst a bad argument could reach is what varic-runner owns --
# and the argument is refused unless it is one plain directory name.
#
# What goes: <repos>/<slug> (the clone), <repos>/.deps-meta/<slug> (its install markers), and
# any merge worktree under ~/.varic/stream-worktrees*/ whose .git points into that clone.
# Ticket worktrees live in each unit's PrivateTmp and went with the unit.
#
# The subprocess launcher (a laptop, no systemd) runs this same file as its own user, with
# VARIC_REPOS_DIR naming its repos dir; sudo's env_reset keeps that unset on a box.
set -eu

[ "$#" -eq 1 ] || { echo "usage: varic-box-purge <owner-repo>" >&2; exit 2; }
slug="$1"
case "$slug" in
  ''|[!A-Za-z0-9]*|*[!A-Za-z0-9._-]*|*..*) echo "varic-box-purge: not a repository name: $slug" >&2; exit 2 ;;
esac
repos="${VARIC_REPOS_DIR:-/var/lib/varic-runner/repos}"
clone="$repos/$slug"

# The claude CLI keeps a transcript per working directory -- and a transcript quotes the source
# it read -- under <config>/projects/<that path, every non-alphanumeric character a dash>. A
# unit now runs with its own config dir (runner_child.py), but a runner from before that wrote
# to the shared one. EXACT names only: a prefix match would take `o-app-2` along with `o-app`.
projects="$HOME/.claude/projects"
transcripts() { rm -rf "$projects/$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g')"; }

for wt in "$HOME"/.varic/stream-worktrees*/merge-*; do
  [ -f "$wt/.git" ] || continue
  case "$(sed -n 's/^gitdir: //p' "$wt/.git")" in
    "$clone/"*) rm -rf "$wt"; transcripts "$wt" ;;
  esac
done
rm -rf "$clone" "$repos/.deps-meta/$slug"
transcripts "$clone"
[ ! -e "$clone" ] && [ ! -e "$repos/.deps-meta/$slug" ]
