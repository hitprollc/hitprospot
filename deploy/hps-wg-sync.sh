#!/bin/bash
# Applique à chaud les pairs WireGuard générés par HitProSpot (sans couper les tunnels existants).
set -euo pipefail
IFACE=${1:-wg0}
PEERS=/etc/hitprospot/wg/peers.conf
[ -f "$PEERS" ] || exit 0
wg syncconf "$IFACE" <(wg-quick strip "$IFACE"; echo; cat "$PEERS")
logger -t hitprospot "pairs WireGuard synchronisés ($(grep -c '^\[Peer\]' "$PEERS") routeurs)"
