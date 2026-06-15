#!/usr/bin/env bash
# Shared helpers for dev-vm host scripts: OS detection + GitHub PAT storage.
# Source it:  . "$(cd "$(dirname "$0")" && pwd)/lib.sh"
# Defines variables/functions only — no side effects. Safe under `set -euo pipefail`.

# --- OS family --------------------------------------------------------------
case "$(uname -s)" in
  Darwin) DEV_VM_OS="darwin" ;;
  *)      DEV_VM_OS="linux"  ;;
esac

DEV_VM_CONFIG_DIR="${DEV_VM_CONFIG_DIR:-$HOME/.config/dev-vm}"

# Secret-store coordinates. Kept identical to the original libsecret attributes
# so PATs stored by earlier versions still resolve after this refactor.
_DEV_VM_SECRET_SERVICE="dev-vm"
_DEV_VM_SECRET_KEY="github-pat"

# --- Secret store backend ---------------------------------------------------
# Echo the native secret tool usable on this host: security | secret-tool | none.
_dev_vm_keystore() {
  if [ "$DEV_VM_OS" = "darwin" ]; then
    command -v security >/dev/null 2>&1 && { echo security; return; }
  else
    command -v secret-tool >/dev/null 2>&1 && { echo secret-tool; return; }
  fi
  echo none
}

# Human-readable label for where the PAT is / would be stored.
pat_store_label() {
  case "$(_dev_vm_keystore)" in
    security)    echo "keychain" ;;
    secret-tool) echo "libsecret" ;;
    *)           echo "$DEV_VM_CONFIG_DIR/pat" ;;
  esac
}

# Store the PAT read from stdin in the best available backend.
pat_store() {
  local pat; pat="$(cat)"
  case "$(_dev_vm_keystore)" in
    security)
      security delete-generic-password \
        -s "$_DEV_VM_SECRET_SERVICE" -a "$_DEV_VM_SECRET_KEY" >/dev/null 2>&1 || true
      # -A: any process run as this user can read it without a GUI prompt —
      # matches the access model of libsecret and the 0600 file fallback.
      # (-w on the command line is briefly visible in `ps`; fine on a personal box.)
      security add-generic-password -A \
        -s "$_DEV_VM_SECRET_SERVICE" -a "$_DEV_VM_SECRET_KEY" \
        -l "dev-vm GitHub PAT" -w "$pat"
      ;;
    secret-tool)
      printf '%s' "$pat" | secret-tool store --label='dev-vm GitHub PAT' \
        service "$_DEV_VM_SECRET_SERVICE" key "$_DEV_VM_SECRET_KEY"
      ;;
    *)
      mkdir -p "$DEV_VM_CONFIG_DIR"; chmod 700 "$DEV_VM_CONFIG_DIR"
      printf '%s' "$pat" > "$DEV_VM_CONFIG_DIR/pat"
      chmod 600 "$DEV_VM_CONFIG_DIR/pat"
      ;;
  esac
}

# Print the PAT to stdout (no trailing newline), or nothing if none configured.
# Precedence: $GITHUB_PAT > native keystore > $CONFIG_DIR/pat. Always exits 0.
pat_lookup() {
  if [ -n "${GITHUB_PAT:-}" ]; then printf '%s' "$GITHUB_PAT"; return 0; fi
  local v
  case "$(_dev_vm_keystore)" in
    security)
      if v="$(security find-generic-password \
                -s "$_DEV_VM_SECRET_SERVICE" -a "$_DEV_VM_SECRET_KEY" -w 2>/dev/null)"; then
        printf '%s' "$v"; return 0
      fi
      ;;
    secret-tool)
      if v="$(secret-tool lookup \
                service "$_DEV_VM_SECRET_SERVICE" key "$_DEV_VM_SECRET_KEY" 2>/dev/null)" \
         && [ -n "$v" ]; then
        printf '%s' "$v"; return 0
      fi
      ;;
  esac
  if [ -f "$DEV_VM_CONFIG_DIR/pat" ]; then cat "$DEV_VM_CONFIG_DIR/pat"; fi
  return 0
}

# --- envsubst resolver ------------------------------------------------------
# Homebrew's gettext is keg-only, so envsubst may not be on PATH on macOS.
# Echo a usable envsubst path, or return 1.
dev_vm_envsubst() {
  if command -v envsubst >/dev/null 2>&1; then command -v envsubst; return 0; fi
  if [ "$DEV_VM_OS" = "darwin" ] && command -v brew >/dev/null 2>&1; then
    local p; p="$(brew --prefix gettext 2>/dev/null)/bin/envsubst"
    if [ -x "$p" ]; then echo "$p"; return 0; fi
  fi
  return 1
}
