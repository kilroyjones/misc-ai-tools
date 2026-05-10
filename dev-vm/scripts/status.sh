#!/usr/bin/env bash
# Show status of one VM or all of them.
# Usage:
#   status.sh                # all VMs + global port forwards
#   status.sh <vm-name>      # detail for one VM
set -euo pipefail

VM_NAME="${1:-}"

if [ -n "$VM_NAME" ]; then
  limactl list "$VM_NAME"
  echo
  echo "Forwarded ports for $VM_NAME:"
  systemctl --user list-units --no-legend --all "dev-vm-port-${VM_NAME}-*" 2>/dev/null \
    | sed 's/^/  /' || echo "  (none)"
  exit 0
fi

limactl list
echo
echo "Forwarded ports (all VMs):"
systemctl --user list-units --no-legend --all 'dev-vm-port-*' 2>/dev/null \
  | sed 's/^/  /' || echo "  (none)"
