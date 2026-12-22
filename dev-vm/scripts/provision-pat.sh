#!/usr/bin/env bash
# Push the host's GitHub PAT into a running VM and run `gh auth login` +
# `gh auth setup-git`. The PAT only ever travels through stdin to limactl
# shell — it's never written to disk on the host or in the rendered Lima YAML.
#
# Behaviour when auth can't be set up (by design, so VM creation never fails on it):
#   * No PAT configured            -> silent no-op, exit 0.
#   * PAT found but GitHub rejects  -> one-line warning, exit 0. The VM is up;
#     fix later with `task vm:setup` then `task lima:provision-pat -- <vm>`.
#
# Usage: provision-pat.sh <vm-name>
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

VM_NAME="${1:?vm name required}"

# Load PAT: $GITHUB_PAT > keychain/libsecret > file.
PAT="$(pat_lookup)"
if [ -z "$PAT" ]; then
  exit 0   # no PAT configured — bypass silently
fi

# `gh auth login --with-token` reads the PAT from stdin; pipe it straight
# through `limactl shell` so it never lands on disk.
if ! printf '%s\n' "$PAT" | limactl shell "$VM_NAME" gh auth login --with-token; then
  {
    echo "warning: gh auth login failed in $VM_NAME — the PAT may be expired or revoked."
    echo "         The VM is up; fix auth with:"
    echo "           task vm:setup && task lima:provision-pat -- $VM_NAME"
  } >&2
  exit 0
fi

# Wire the git credential helper (non-fatal if it hiccups).
limactl shell "$VM_NAME" gh auth setup-git \
  || echo "warning: 'gh auth setup-git' failed in $VM_NAME (HTTPS git credential helper not wired)." >&2

echo "PAT provisioned in $VM_NAME"
