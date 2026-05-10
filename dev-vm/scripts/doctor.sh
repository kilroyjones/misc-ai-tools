#!/usr/bin/env bash
# Health checks: PAT validity, gh auth status across VMs, disk pressure, lingering.
set -euo pipefail

CONFIG_DIR="$HOME/.config/dev-vm"

echo "== dev-vm doctor =="
echo

# --- Host: PAT --------------------------------------------------------------
PAT=""
PAT_SRC=""
if command -v secret-tool >/dev/null 2>&1 \
   && secret-tool lookup service dev-vm key github-pat >/dev/null 2>&1; then
  PAT="$(secret-tool lookup service dev-vm key github-pat)"
  PAT_SRC="libsecret"
elif [ -f "$CONFIG_DIR/pat" ]; then
  PAT="$(cat "$CONFIG_DIR/pat")"
  PAT_SRC="$CONFIG_DIR/pat"
fi

if [ -z "$PAT" ]; then
  echo "PAT:           NOT FOUND — run task vm:setup"
else
  if curl -fsS -o /dev/null -H "Authorization: Bearer $PAT" https://api.github.com/user; then
    echo "PAT ($PAT_SRC): valid"
  else
    echo "PAT ($PAT_SRC): INVALID or expired — re-run task vm:setup"
  fi
fi

# --- Host: lingering --------------------------------------------------------
if loginctl show-user "$USER" 2>/dev/null | grep -q 'Linger=yes'; then
  echo "Lingering:     enabled"
else
  echo "Lingering:     DISABLED — port forwards won't survive logout. Fix: loginctl enable-linger \$USER"
fi

# --- Host: KVM --------------------------------------------------------------
if [ -e /dev/kvm ] && [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
  echo "KVM:           ok"
elif [ -e /dev/kvm ]; then
  echo "KVM:           present but not accessible — sudo usermod -aG kvm \$USER"
else
  echo "KVM:           not present (slow software emulation will be used)"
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
