#!/usr/bin/env bash
# Install host-side dependencies for dev-vm.
# Idempotent — re-running only installs what's missing.
# Requires sudo for system-package operations.
set -euo pipefail

LIMA_VERSION="${LIMA_VERSION:-1.0.4}"

# --- Detect package manager --------------------------------------------------
if   command -v apt-get >/dev/null 2>&1; then PKG=apt
elif command -v dnf     >/dev/null 2>&1; then PKG=dnf
elif command -v pacman  >/dev/null 2>&1; then PKG=pacman
elif command -v zypper  >/dev/null 2>&1; then PKG=zypper
elif [ "$(uname)" = "Darwin" ];           then PKG=brew
else
  echo "Unsupported OS — install jq curl gettext git openssh qemu lima task manually" >&2
  exit 1
fi
echo "Detected package manager: $PKG"

# --- System packages ---------------------------------------------------------
need_install() { ! command -v "$1" >/dev/null 2>&1; }

case "$PKG" in
  apt)
    PKGS=()
    need_install jq        && PKGS+=(jq)
    need_install curl      && PKGS+=(curl)
    need_install envsubst  && PKGS+=(gettext-base)
    need_install git       && PKGS+=(git)
    need_install ssh       && PKGS+=(openssh-client)
    need_install secret-tool && PKGS+=(libsecret-tools)
    # qemu — lima needs qemu-system-x86_64 (or aarch64 on ARM hosts)
    if ! command -v qemu-system-x86_64 >/dev/null && ! command -v qemu-system-aarch64 >/dev/null; then
      PKGS+=(qemu-system-x86 qemu-utils)
    fi
    if [ "${#PKGS[@]}" -gt 0 ]; then
      sudo apt-get update
      sudo apt-get install -y "${PKGS[@]}"
    else
      echo "All apt packages already present"
    fi
    ;;
  dnf)
    PKGS=()
    need_install jq        && PKGS+=(jq)
    need_install curl      && PKGS+=(curl)
    need_install envsubst  && PKGS+=(gettext)
    need_install git       && PKGS+=(git)
    need_install ssh       && PKGS+=(openssh-clients)
    need_install secret-tool && PKGS+=(libsecret)
    if ! command -v qemu-system-x86_64 >/dev/null && ! command -v qemu-system-aarch64 >/dev/null; then
      PKGS+=(qemu-kvm qemu-img)
    fi
    [ "${#PKGS[@]}" -gt 0 ] && sudo dnf install -y "${PKGS[@]}" || echo "All dnf packages already present"
    ;;
  pacman)
    PKGS=()
    need_install jq        && PKGS+=(jq)
    need_install curl      && PKGS+=(curl)
    need_install envsubst  && PKGS+=(gettext)
    need_install git       && PKGS+=(git)
    need_install ssh       && PKGS+=(openssh)
    need_install secret-tool && PKGS+=(libsecret)
    if ! command -v qemu-system-x86_64 >/dev/null && ! command -v qemu-system-aarch64 >/dev/null; then
      PKGS+=(qemu-base qemu-system-x86)
    fi
    [ "${#PKGS[@]}" -gt 0 ] && sudo pacman -S --noconfirm --needed "${PKGS[@]}" || echo "All pacman packages already present"
    ;;
  zypper)
    PKGS=()
    need_install jq        && PKGS+=(jq)
    need_install curl      && PKGS+=(curl)
    need_install envsubst  && PKGS+=(gettext-runtime)
    need_install git       && PKGS+=(git)
    need_install ssh       && PKGS+=(openssh-clients)
    need_install secret-tool && PKGS+=(libsecret-tools)
    if ! command -v qemu-system-x86_64 >/dev/null && ! command -v qemu-system-aarch64 >/dev/null; then
      PKGS+=(qemu-x86 qemu-tools)
    fi
    [ "${#PKGS[@]}" -gt 0 ] && sudo zypper install -y "${PKGS[@]}" || echo "All zypper packages already present"
    ;;
  brew)
    command -v brew >/dev/null 2>&1 || {
      echo "Homebrew not found. Install it first:" >&2
      echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"' >&2
      exit 1
    }
    for p in jq gettext git lima qemu; do
      brew list "$p" >/dev/null 2>&1 || brew install "$p"
    done
    # gettext is keg-only on Homebrew — envsubst isn't symlinked onto PATH.
    # Expose it via ~/.local/bin (which setup adds to PATH) so render-template works.
    GETTEXT_PREFIX="$(brew --prefix gettext 2>/dev/null || true)"
    if [ -n "$GETTEXT_PREFIX" ] && [ -x "$GETTEXT_PREFIX/bin/envsubst" ]; then
      mkdir -p "$HOME/.local/bin"
      ln -sf "$GETTEXT_PREFIX/bin/envsubst" "$HOME/.local/bin/envsubst"
    fi
    ;;
esac

# --- task (go-task) ----------------------------------------------------------
if ! command -v task >/dev/null 2>&1; then
  echo "Installing task to ~/.local/bin"
  mkdir -p "$HOME/.local/bin"
  curl -sL https://taskfile.dev/install.sh | sh -s -- -d -b "$HOME/.local/bin"
  echo "(Make sure ~/.local/bin is on \$PATH)"
else
  echo "task already installed: $(command -v task)"
fi

# --- lima --------------------------------------------------------------------
if [ "$PKG" = "brew" ]; then
  : # already handled above
elif ! command -v limactl >/dev/null 2>&1; then
  ARCH="$(uname -m)"
  case "$ARCH" in
    x86_64)  LIMA_ARCH=x86_64 ;;
    aarch64|arm64) LIMA_ARCH=aarch64 ;;
    *) echo "Unsupported arch for prebuilt Lima: $ARCH" >&2; exit 1 ;;
  esac
  echo "Installing Lima $LIMA_VERSION to ~/.local"
  mkdir -p "$HOME/.local/bin" "$HOME/.local/share"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  curl -fsSL "https://github.com/lima-vm/lima/releases/download/v${LIMA_VERSION}/lima-${LIMA_VERSION}-Linux-${LIMA_ARCH}.tar.gz" \
    | tar -xz -C "$TMP"
  cp -r "$TMP"/bin/*    "$HOME/.local/bin/"
  cp -r "$TMP"/share/*  "$HOME/.local/share/" 2>/dev/null || true
  echo "Installed limactl to $HOME/.local/bin/limactl"
else
  echo "lima already installed: $(command -v limactl)"
fi

# --- Virtualization access ---------------------------------------------------
if [ "$(uname)" = "Darwin" ]; then
  echo "Virtualization: Apple hypervisor (vz/hvf) — no KVM needed"
elif [ -e /dev/kvm ]; then
  if [ ! -r /dev/kvm ] || [ ! -w /dev/kvm ]; then
    echo
    echo "warning: /dev/kvm exists but $USER cannot read/write it."
    echo "         VMs will fall back to slow software emulation."
    echo "         Fix: sudo usermod -aG kvm $USER  (then log out and back in)"
  else
    echo "KVM access: ok"
  fi
else
  echo "warning: /dev/kvm not present — hardware virtualization may be disabled in BIOS"
fi

echo
echo "Dependency install complete."
