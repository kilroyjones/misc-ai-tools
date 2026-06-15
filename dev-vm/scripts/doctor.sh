#!/usr/bin/env bash
# Health checks: PAT validity, gh auth status across VMs, disk pressure, lingering.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
. "$DIR/lib.sh"

CONFIG_DIR="$HOME/.config/dev-vm"

echo "== dev-vm doctor =="
echo

# --- Host: PAT --------------------------------------------------------------
PAT="$(pat_lookup)"
if [ -z "$PAT" ]; then
  echo "PAT:           NOT FOUND — run task vm:setup"
else
  if curl -fsS -o /dev/null -H "Authorization: Bearer $PAT" https://api.github.com/user; then
    echo "PAT ($(pat_store_label)): valid"
  else
    echo "PAT ($(pat_store_label)): INVALID or expired — re-run task vm:setup"
  fi
fi

# --- Host: virtualization + port-forward persistence ------------------------
if [ "$DEV_VM_OS" = "darwin" ]; then
  echo "Virtualization: Apple hypervisor (vz/hvf) — always available"
  echo "Port forwards: launchd LaunchAgents (run while logged in)"
else
  if loginctl show-user "$USER" 2>/dev/null | grep -q 'Linger=yes'; then
    echo "Lingering:     enabled"
  else
    echo "Lingering:     DISABLED — port forwards won't survive logout. Fix: loginctl enable-linger \$USER"
  fi
  if [ -e /dev/kvm ] && [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
    echo "KVM:           ok"
  elif [ -e /dev/kvm ]; then
    echo "KVM:           present but not accessible — sudo usermod -aG kvm \$USER"
  else
    echo "KVM:           not present (slow software emulation will be used)"
  fi
fi

# --- VMs --------------------------------------------------------------------
echo
echo "VMs:"
if ! command -v limactl >/dev/null 2>&1; then
  echo "  limactl not installed — run task vm:install-deps"
  exit 0
fi

VM_JSON="$(limactl list --json 2>/dev/null || echo '')"
if [ -z "$VM_JSON" ]; then
  echo "  (none)"
  exit 0
fi

# limactl list --json emits one JSON object per line
echo "$VM_JSON" | while IFS= read -r line; do
  [ -z "$line" ] && continue
  name="$(echo "$line"  | jq -r .name)"
  state="$(echo "$line" | jq -r .status)"
  echo "  - $name ($state)"
  if [ "$state" = "Running" ]; then
    if limactl shell "$name" gh auth status >/dev/null 2>&1; then
      echo "      gh auth: ok"
    else
      echo "      gh auth: NOT CONFIGURED or token expired"
    fi
    df_line="$(limactl shell "$name" df -h / 2>/dev/null | tail -1 || true)"
    if [ -n "$df_line" ]; then
      used="$(echo "$df_line"  | awk '{print $5}')"
      avail="$(echo "$df_line" | awk '{print $4}')"
      echo "      disk:    $used used, $avail available"
    fi
  fi
done
