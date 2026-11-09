#!/usr/bin/env bash
# Keep setup cages off the box's neighbours. Installed as /usr/local/sbin/varic-cage-egress and
# run by varic-cage-egress.service at boot and on every docker (re)start. Idempotent: every run
# builds its chains NEW, jumps to them, then lets the old ones go -- so a re-run never leaves a
# moment with no guard in front of the cage, and running it twice leaves one copy of each rule.
#
# In a cage the classifier runs everything but privilege escalation, so this is the wall
# between an install script and a cloud VM's metadata service (169.254.169.254 hands out the
# VM's credentials) and whatever else the box can reach privately. The public internet stays
# open: npm, pip and git clones are the point of setup. DNS opens only to the resolvers docker's
# embedded DNS forwards to (the host's, which can be private or link-local on a cloud VM); any
# other :53 is just a port.
#
# Two chains, both keyed on the cage network's subnet (read from docker, never pinned twice):
#   VARIC-CAGE     jumped from DOCKER-USER (forwarded traffic): drop link-local, RFC 1918, CGNAT.
#   VARIC-CAGE-IN  jumped from INPUT (traffic to the box itself: its private IP, the bridge
#                  gateway, a database bound to 0.0.0.0): drop everything not a reply.
# Replies (ESTABLISHED,RELATED) pass both, or a published loopback port could not answer.
#
# The agent reads $MARK before it puts a cage on this network (setup_engine/cage_net.py): it is
# removed first and written last, so a run that fails halfway leaves cages off the network and
# the classifier asking before network commands, never a cage on an unguarded bridge.
#
# IPv4 only. The network is created with IPv6 off (install_host_agent.sh), so a cage has no v6
# route to guard; a network someone re-created with IPv6 on is NOT covered by these rules.
#
# docker only. Rootless podman's slirp/pasta egress never crosses these chains; see
# docs/SETUP_CAGE.md for what that leaves.
set -euo pipefail

NET="${VARIC_CAGE_NETWORK:-varic-setup-cage}"
MARK="${VARIC_CAGE_EGRESS_MARK:-/run/varic-cage-egress.ok}"
BLOCKED="169.254.0.0/16 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10"
# systemd-resolved's stub (127.0.0.53) is useless to docker; it forwards to the upstreams here.
RESOLV="${VARIC_CAGE_RESOLV:-/etc/resolv.conf}"
[ -z "${VARIC_CAGE_RESOLV:-}" ] && [ -f /run/systemd/resolve/resolv.conf ] \
  && RESOLV=/run/systemd/resolve/resolv.conf
RESOLVERS="$(awk '$1 == "nameserver" && $2 !~ /^127\./ && $2 !~ /:/ {print $2}' "$RESOLV")"

SUBNET="$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' "$NET" 2>/dev/null | awk '{print $1}')"
if [ -z "$SUBNET" ]; then
  rm -f "$MARK"
  echo "varic-cage-egress: no docker network $NET — nothing to guard" >&2
  exit 0
fi

rm -f "$MARK"

# Drop a chain and its jump, if they exist. Only ever a -NEW leftover, or the old guard AFTER
# its replacement is jumped to.
drop() {  # parent, chain
  if iptables -C "$1" -s "$SUBNET" -j "$2" >/dev/null 2>&1; then
    iptables -D "$1" -s "$SUBNET" -j "$2"
  fi
  iptables -F "$2" 2>/dev/null || true
  iptables -X "$2" 2>/dev/null || true
}

# Build CHAIN-NEW whole, jump to it at the top, then let the old CHAIN go and take its name.
swap() {  # parent, chain — the rules arrive on stdin, one `iptables -A` argument list a line
  drop "$1" "$2-NEW"
  iptables -N "$2-NEW"
  while read -r rule; do
    # shellcheck disable=SC2086  # a rule is its argument list, split on spaces
    [ -n "$rule" ] && iptables -A "$2-NEW" $rule
  done
  iptables -I "$1" 1 -s "$SUBNET" -j "$2-NEW"
  drop "$1" "$2"
  iptables -E "$2-NEW" "$2"
}

# docker creates DOCKER-USER when it starts; this unit runs After=docker.service.
iptables -N DOCKER-USER 2>/dev/null || true

{
  echo "-m conntrack --ctstate ESTABLISHED,RELATED -j RETURN"
  for ns in $RESOLVERS; do
    echo "-d $ns -p udp --dport 53 -j RETURN"
    echo "-d $ns -p tcp --dport 53 -j RETURN"
  done
  for range in $BLOCKED; do
    echo "-d $range -j DROP"
  done
} | swap DOCKER-USER VARIC-CAGE

printf '%s\n' "-m conntrack --ctstate ESTABLISHED,RELATED -j RETURN" "-j DROP" \
  | swap INPUT VARIC-CAGE-IN

echo "$SUBNET" > "$MARK"
echo "varic-cage-egress: $NET ($SUBNET) cannot reach $BLOCKED or this box"
