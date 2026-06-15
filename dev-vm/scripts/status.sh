#!/usr/bin/env bash
# Show status of one VM or all of them, plus their port forwards.
# Usage:
#   status.sh                # all VMs + port forwards
#   status.sh <vm-name>      # detail for one VM
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

VM_NAME="${1:-}"

# Print indented port-forward labels whose name starts with $1, or "(none)".
list_forwards() {
  local prefix="$1" out
  if [ "$DEV_VM_OS" = "darwin" ]; then
    out="$(launchctl list 2>/dev/null \
           | awk -v p="$prefix" 'index($3, p) == 1 { print "  " $3 }')" || true
  else
    out="$(systemctl --user list-units --no-legend --all "${prefix}*" 2>/dev/null \
           | sed 's/^/  /')" || true
  fi
  if [ -n "$out" ]; then printf '%s\n' "$out"; else echo "  (none)"; fi
}

if [ -n "$VM_NAME" ]; then
  limactl list "$VM_NAME"
  echo
  echo "Forwarded ports for $VM_NAME:"
  list_forwards "dev-vm-port-${VM_NAME}-"
  exit 0
fi

limactl list
echo
echo "Forwarded ports (all VMs):"
list_forwards "dev-vm-port-"
