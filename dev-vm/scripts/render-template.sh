#!/usr/bin/env bash
# Render lima/template.yaml.tmpl to stdout with host config interpolated.
# Usage: render-template.sh <vm-name>
#
# Note: GITHUB_PAT is NOT interpolated here — it's pushed to the VM post-boot
# via `provision-pat.sh` so it never lands on host disk in the rendered yaml.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

VM_NAME="${1:?Usage: render-template.sh <vm-name>}"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TEMPLATE="$REPO_DIR/lima/template.yaml.tmpl"
KNOWN_HOSTS="$REPO_DIR/lima/github-known-hosts"
CONFIG_DIR="$HOME/.config/dev-vm"

[ -f "$TEMPLATE" ]    || { echo "Missing template: $TEMPLATE" >&2; exit 1; }
[ -f "$KNOWN_HOSTS" ] || { echo "Missing known-hosts: $KNOWN_HOSTS" >&2; exit 1; }
[ -f "$CONFIG_DIR/config.yml" ] || { echo "Run task vm:setup first." >&2; exit 1; }

# Read defaults / overrides
: "${VM_CPUS:=4}"
: "${VM_MEM:=8GiB}"
: "${VM_DISK:=40GiB}"
: "${IMAGE:=24.04}"

export VM_NAME VM_CPUS VM_MEM VM_DISK IMAGE
export HOST_GIT_NAME="$(git config --global user.name)"
export HOST_GIT_EMAIL="$(git config --global user.email)"

# Indent known-hosts content so it nests inside `cat <<KHEOF` heredoc that
# itself sits inside a YAML `script: |` block at indent 4.
export GITHUB_KNOWN_HOSTS_INDENTED="$(sed 's/^/    /' "$KNOWN_HOSTS")"

# Allowlist — only these vars get substituted; $HOME, $(...), $USER in scripts
# pass through untouched.
ENVSUBST="$(dev_vm_envsubst)" || {
  echo "envsubst not found. Install gettext (task vm:install-deps)." >&2
  exit 1
}
"$ENVSUBST" '$VM_NAME $VM_CPUS $VM_MEM $VM_DISK $IMAGE $HOST_GIT_NAME $HOST_GIT_EMAIL $GITHUB_KNOWN_HOSTS_INDENTED' \
  < "$TEMPLATE"
