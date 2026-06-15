#!/usr/bin/env bash
# Forward a port from a VM to the host with a supervised background `ssh -L`.
# Supervisor is the host init system: systemd --user (Linux) or a launchd
# LaunchAgent (macOS). Auto-restarts on failure.
# Usage: forward-port.sh <vm-name> <vm-port>[:<host-port>] [--public]
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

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

LABEL="dev-vm-port-${VM_NAME}-${VM_PORT}"
SSH_BIN="$(command -v ssh || echo /usr/bin/ssh)"

if [ "$DEV_VM_OS" = "darwin" ]; then
  # --- launchd LaunchAgent (macOS) ------------------------------------------
  PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  launchctl unload "$PLIST" 2>/dev/null || true   # replace any prior instance
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${SSH_BIN}</string>
    <string>-N</string>
    <string>-o</string><string>ExitOnForwardFailure=yes</string>
    <string>-o</string><string>ServerAliveInterval=30</string>
    <string>-L</string><string>${BIND_HOST}:${HOST_PORT}:localhost:${VM_PORT}</string>
    <string>${VM_NAME}</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key>
  <dict><key>SuccessfulExit</key><false/></dict>
</dict>
</plist>
EOF
  launchctl load -w "$PLIST"
  echo "Forwarded ${VM_NAME}:${VM_PORT} -> ${BIND_HOST}:${HOST_PORT}"
  echo "LaunchAgent: $LABEL  (launchctl list | grep $LABEL)"
else
  # --- systemd --user unit (Linux) ------------------------------------------
  UNIT_DIR="$HOME/.config/systemd/user"
  UNIT_NAME="${LABEL}.service"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/$UNIT_NAME" <<EOF
[Unit]
Description=dev-vm port forward $VM_NAME:$VM_PORT -> $BIND_HOST:$HOST_PORT
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=${SSH_BIN} -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \\
  -L ${BIND_HOST}:${HOST_PORT}:localhost:${VM_PORT} ${VM_NAME}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "$UNIT_NAME"
  echo "Forwarded ${VM_NAME}:${VM_PORT} -> ${BIND_HOST}:${HOST_PORT}"
  echo "Unit: $UNIT_NAME  (systemctl --user status $UNIT_NAME)"
fi
