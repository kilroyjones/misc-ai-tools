#!/usr/bin/env bash
# Tear down a port-forward systemd --user unit.
# Usage: unforward-port.sh <vm-name> <vm-port>
set -euo pipefail

VM_NAME="${1:?vm name required}"
VM_PORT="${2:?port required}"

UNIT_NAME="dev-vm-port-${VM_NAME}-${VM_PORT}.service"
UNIT_PATH="$HOME/.config/systemd/user/$UNIT_NAME"

if [ ! -f "$UNIT_PATH" ]; then
  echo "No such forward: $UNIT_NAME" >&2
  exit 1
fi

systemctl --user disable --now "$UNIT_NAME" || true
rm -f "$UNIT_PATH"
systemctl --user daemon-reload

echo "Removed forward: $UNIT_NAME"
