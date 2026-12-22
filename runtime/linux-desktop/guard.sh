#!/usr/bin/env bash
# The desktop's first program, as root with only the powers to set up its network and leave: it refuses connections to
# private and special addresses (the host, the LAN, the other desktops, cloud metadata services), so the desktop reaches
# the internet only; then it becomes the user "desktop" with no capabilities, none it could ever regain, and starts the
# desktop. The container's own loopback, neighbour discovery (which IPv6 needs) and DNS to any address pass first: name
# servers sit on such addresses. Rejected, not dropped: an app that tries fails at once. A failure stops the container before the
# desktop starts, so the launcher reports a failed start.
set -euo pipefail

nft -f - <<'EOF'
table inet guard {
  chain output {
    type filter hook output priority 0; policy accept;
    oifname "lo" accept
    icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert } accept
    meta l4proto { tcp, udp } th dport 53 accept
    ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 168.63.129.16, 224.0.0.0/4, 240.0.0.0/4 } counter reject with icmpx admin-prohibited
    ip6 daddr { 64:ff9b::/96, fc00::/7, fe80::/10 } counter reject with icmpx admin-prohibited
  }
}
EOF

export HOME=/home/desktop USER=desktop LOGNAME=desktop
exec setpriv --reuid=1000 --regid=1000 --init-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
    tini -- start-desktop
