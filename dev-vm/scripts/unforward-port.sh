#!/usr/bin/env bash
# Tear down a port-forward created by forward-port.sh.
# Removes the systemd --user unit (Linux) or launchd LaunchAgent (macOS).
# Usage: unforward-port.sh <vm-name> <vm-port>
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

VM_NAME="${1:?vm name required}"
VM_PORT="${2:?port required}"
LABEL="dev-vm-port-${VM_NAME}-${VM_PORT}"

if [ "$DEV_VM_OS" = "darwin" ]; then
  PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
  if [ ! -f "$PLIST" ]; then
    echo "No such forward: $LABEL" >&2
    exit 1
  fi
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed forward: $LABEL"
else
  UNIT_NAME="${LABEL}.service"
  UNIT_PATH="$HOME/.config/systemd/user/$UNIT_NAME"
  if [ ! -f "$UNIT_PATH" ]; then
    echo "No such forward: $UNIT_NAME" >&2
    exit 1
  fi
  systemctl --user disable --now "$UNIT_NAME" || true
  rm -f "$UNIT_PATH"
  systemctl --user daemon-reload
  echo "Removed forward: $UNIT_NAME"
fi
