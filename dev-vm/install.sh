#!/usr/bin/env bash
# dev-vm bootstrap installer for Linux and macOS.
#
#   ./install.sh
#
# Installs `task` (go-task) if missing, then runs the full host dependency
# install (lima, qemu, jq, gettext, secret store, ...). After it finishes:
#
#   task vm:setup
#
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/scripts/lib.sh"

echo "== dev-vm install ($DEV_VM_OS) =="

# On macOS everything goes through Homebrew — require it up front with a clear
# message rather than failing deep inside install-deps.sh.
if [ "$DEV_VM_OS" = "darwin" ] && ! command -v brew >/dev/null 2>&1; then
  cat >&2 <<'EOF'
Homebrew is required on macOS but was not found. Install it first:

  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

then re-run ./install.sh
EOF
  exit 1
fi

# 1. Bootstrap go-task (needed to run everything else).
if ! command -v task >/dev/null 2>&1; then
  echo "Installing task..."
  if [ "$DEV_VM_OS" = "darwin" ]; then
    brew install go-task
  else
    mkdir -p "$HOME/.local/bin"
    curl -sL https://taskfile.dev/install.sh | sh -s -- -d -b "$HOME/.local/bin"
  fi
fi
export PATH="$HOME/.local/bin:$PATH"
command -v task >/dev/null 2>&1 \
  || { echo "task install failed — ensure ~/.local/bin is on your PATH and retry." >&2; exit 1; }

# 2. Host dependencies (lima, qemu, jq, gettext, ...).
"$DIR/scripts/install-deps.sh"

cat <<EOF

== Bootstrap complete ==
If this is a fresh shell, make sure ~/.local/bin is on your PATH:
  export PATH="\$HOME/.local/bin:\$PATH"

Next:
  task vm:setup
EOF
