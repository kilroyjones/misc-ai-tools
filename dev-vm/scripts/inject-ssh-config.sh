#!/usr/bin/env bash
# Add or remove a per-VM Host block in ~/.ssh/config, sourced from
# `limactl show-ssh --format=config`. The Host alias is rewritten from
# Lima's default `lima-<name>` to the bare `<name>` so commands like
# `ssh mybox` and `code --remote ssh-remote+mybox` work directly.
#
# Usage:
#   inject-ssh-config.sh <vm-name>             # add/update
#   inject-ssh-config.sh --remove <vm-name>    # remove
set -euo pipefail

if [ "${1:-}" = "--remove" ]; then
  REMOVE=1; VM_NAME="${2:?VM name required}"
else
  REMOVE=0; VM_NAME="${1:?VM name required}"
fi

CONFIG="$HOME/.ssh/config"
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
touch "$CONFIG"
chmod 600 "$CONFIG"

START="# >>> dev-vm:$VM_NAME >>>"
END="# <<< dev-vm:$VM_NAME <<<"

# Strip any existing block for this VM (idempotent).
TMP="$(mktemp)"
awk -v s="$START" -v e="$END" '
  $0 == s { skip = 1; next }
  $0 == e { skip = 0; next }
  !skip   { print }
' "$CONFIG" > "$TMP"
mv "$TMP" "$CONFIG"
chmod 600 "$CONFIG"

if [ "$REMOVE" = "1" ]; then
  echo "Removed SSH config block for $VM_NAME"
  exit 0
fi

# Pull the SSH config from Lima itself, rename Host alias.
LIMA_BLOCK="$(limactl show-ssh --format=config "$VM_NAME" 2>/dev/null)" || {
  echo "limactl show-ssh failed for $VM_NAME — is the VM running?" >&2
  exit 1
}

# Replace `Host lima-<name>` with `Host <name>` so the alias is just <name>.
RENAMED="$(echo "$LIMA_BLOCK" | sed -E "s/^Host lima-${VM_NAME}\$/Host ${VM_NAME}/")"

{
  printf '%s\n' "$START"
  printf '%s\n' "$RENAMED"
  printf '%s\n' "$END"
} >> "$CONFIG"

echo "Wrote SSH config block for $VM_NAME (Host alias: $VM_NAME)"
