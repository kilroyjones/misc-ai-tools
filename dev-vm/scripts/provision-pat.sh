#!/usr/bin/env bash
# Push the host's GitHub PAT into a running VM and run `gh auth login` +
# `gh auth setup-git`. The PAT only ever travels through stdin to limactl
# shell — it's never written to disk on the host or in the rendered Lima
# YAML.
# Usage: provision-pat.sh <vm-name>
set -euo pipefail

VM_NAME="${1:?vm name required}"
CONFIG_DIR="$HOME/.config/dev-vm"

# --- Load PAT from libsecret or file ----------------------------------------
PAT=""
if command -v secret-tool >/dev/null 2>&1 \
   && secret-tool lookup service dev-vm key github-pat >/dev/null 2>&1; then
  PAT="$(secret-tool lookup service dev-vm key github-pat)"
elif [ -f "$CONFIG_DIR/pat" ]; then
  PAT="$(cat "$CONFIG_DIR/pat")"
fi
[ -z "$PAT" ] && { echo "No PAT found — run task vm:setup" >&2; exit 1; }

# --- Push into the VM via stdin --------------------------------------------
# `gh auth login --with-token` reads the PAT from stdin. We pipe it directly
# through `limactl shell`, which forwards stdin into the VM process.
printf '%s\n' "$PAT" | limactl shell "$VM_NAME" gh auth login --with-token

# Wire git credential helper
limactl shell "$VM_NAME" gh auth setup-git

echo "PAT provisioned in $VM_NAME"
