#!/usr/bin/env bash
# Forward a port from a VM to the host via a systemd --user unit running ssh -L.
# Usage: forward-port.sh <vm-name> <vm-port>[:<host-port>] [--public]
set -euo pipefail

VM_NAME="${1:?vm name required}"
PORT_SPEC="${2:?port required (e.g. 3000 or 3000:8080)}"
BIND_HOST="127.0.0.1"
if [ "${3:-}" = "--public" ]; then
  BIND_HOST="0.0.0.0"
fi

VM_PORT="${PORT_SPEC%%:*}"
if [[ "$PORT_SPEC" == *:* ]]; then
  HOST_PORT="${PORT_SPEC##*:}"
else
  HOST_PORT="$VM_PORT"
fi

if ! [[ "$VM_PORT" =~ ^[0-9]+$ ]] || ! [[ "$HOST_PORT" =~ ^[0-9]+$ ]]; then
  echo "Invalid port spec: $PORT_SPEC" >&2
  exit 1
fi

UNIT_DIR="$HOME/.config/systemd/user"
UNIT_NAME="dev-vm-port-${VM_NAME}-${VM_PORT}.service"
mkdir -p "$UNIT_DIR"

cat > "$UNIT_DIR/$UNIT_NAME" <<EOF
[Unit]
Description=dev-vm port forward $VM_NAME:$VM_PORT -> $BIND_HOST:$HOST_PORT
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \\
  -L ${BIND_HOST}:${HOST_PORT}:localhost:${VM_PORT} ${VM_NAME}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now "$UNIT_NAME"

echo "Forwarded ${VM_NAME}:${VM_PORT} -> ${BIND_HOST}:${HOST_PORT}"
echo "Unit: $UNIT_NAME (systemctl --user status $UNIT_NAME)"
