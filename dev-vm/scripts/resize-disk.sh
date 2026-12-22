#!/usr/bin/env bash
# Grow a VM's root disk. Lima has no command for this on the main disk
# (`limactl disk resize` only handles additional disks, and changing `disk:` in
# lima.yaml doesn't touch an existing diffdisk), so:
#   1. stop the VM (qemu-img needs the image unlocked)
#   2. qemu-img resize the diffdisk, and sync `disk:` in lima.yaml
#   3. boot, grow the root partition + filesystem (cloud-init's growpart usually
#      already did it on boot; running it again is a harmless no-op)
#   4. put the VM back the way we found it (stopped stays stopped)
#
# Grow only — shrinking a disk image under a live filesystem destroys data.
# Re-running with the same size is safe and finishes a partially-failed run.
#
# Usage: resize-disk.sh <vm-name> <size>     size: 80, 80G, 80GiB, 1T, 1TiB
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"

usage() { echo "Usage: task vm:resize -- <name> <size>   (e.g. 80GiB, 1TiB)" >&2; exit 1; }
die()   { echo "error: $*" >&2; exit 1; }

VM="${1:-}"
SIZE_ARG="${2:-}"
[ -n "$VM" ] && [ -n "$SIZE_ARG" ] || usage

# --- Parse size --------------------------------------------------------------
# Binary units only, matching Lima's GiB convention. Bare number = GiB.
shopt -s nocasematch
if [[ "$SIZE_ARG" =~ ^([0-9]+)(g|gib)?$ ]]; then
  N="${BASH_REMATCH[1]}"; UNIT="GiB"; MULT=$((1024 ** 3))
elif [[ "$SIZE_ARG" =~ ^([0-9]+)(t|tib)$ ]]; then
  N="${BASH_REMATCH[1]}"; UNIT="TiB"; MULT=$((1024 ** 4))
else
  die "can't parse size '$SIZE_ARG' — use e.g. 80GiB or 1TiB"
fi
shopt -u nocasematch
N=$((10#$N))   # strip leading zeros so bash doesn't read it as octal
[ "$N" -gt 0 ] || die "size must be greater than zero"
NEW_BYTES=$((N * MULT))
NEW_LABEL="${N}${UNIT}"

# --- Inspect the VM and its disk ---------------------------------------------
# `limactl list <unknown>` still exits 0, so check membership explicitly.
# (Not grep -q: exiting early can SIGPIPE limactl and trip pipefail.)
limactl list -q | grep -xF "$VM" >/dev/null \
  || die "no VM named '$VM' — see \`task vm:status\`"

INFO="$(limactl list --json "$VM")"
STATUS="$(jq -r .status <<<"$INFO")"
LIMA_DIR="$(jq -r .dir <<<"$INFO")"
LIMA_BYTES="$(jq -r .disk <<<"$INFO")"
DISK="$LIMA_DIR/diffdisk"
[ -f "$DISK" ] || die "disk image not found: $DISK"

case "$STATUS" in
  Running|Stopped) ;;
  *) die "VM '$VM' is '$STATUS' — it must be Running or Stopped to resize" ;;
esac

# -U: read metadata without taking the lock, so this works while the VM runs.
IMG="$(qemu-img info -U --output=json "$DISK")"
FORMAT="$(jq -r .format <<<"$IMG")"
CUR_BYTES="$(jq -r '."virtual-size"' <<<"$IMG")"
SNAPS="$(jq -r '(.snapshots // []) | map(.name) | join(", ")' <<<"$IMG")"

gib() { awk -v b="$1" 'BEGIN { printf "%.1fGiB", b / 1073741824 }'; }

if [ "$NEW_BYTES" -lt "$CUR_BYTES" ]; then
  die "'$VM' is already $(gib "$CUR_BYTES"); $NEW_LABEL would shrink it. Shrinking isn't supported."
fi

NEED_IMAGE_RESIZE=0; [ "$NEW_BYTES" -gt "$CUR_BYTES" ] && NEED_IMAGE_RESIZE=1
NEED_YAML_SYNC=0;    [ "$NEW_BYTES" != "$LIMA_BYTES" ] && NEED_YAML_SYNC=1

# qemu-img refuses to resize qcow2 images that carry internal snapshots.
if [ "$NEED_IMAGE_RESIZE" = 1 ] && [ -n "$SNAPS" ]; then
  die "'$VM' has snapshots ($SNAPS); qemu-img can't resize it until they're deleted:
  limactl snapshot delete $VM --tag <name>"
fi

# --- Resize the image (VM must be stopped) -----------------------------------
WAS_RUNNING=0; [ "$STATUS" = "Running" ] && WAS_RUNNING=1
LEFT_STOPPED=0   # 1 while a VM we found running is stopped by us

on_err() {
  echo >&2
  echo "Resize of '$VM' did not finish. Re-running the same command is safe." >&2
  if [ "$LEFT_STOPPED" = 1 ]; then
    echo "It is stopped now. To just bring it back up: task vm:resume -- $VM" >&2
  fi
}
trap on_err ERR

if [ "$NEED_IMAGE_RESIZE" = 1 ] || [ "$NEED_YAML_SYNC" = 1 ]; then
  if [ "$STATUS" = "Running" ]; then
    echo "==> Stopping $VM"
    limactl stop "$VM"
    STATUS="Stopped"
    LEFT_STOPPED=1
  fi

  if [ "$NEED_IMAGE_RESIZE" = 1 ]; then
    echo "==> Growing disk image $(gib "$CUR_BYTES") -> $NEW_LABEL"
    qemu-img resize -f "$FORMAT" "$DISK" "$NEW_BYTES"
  else
    echo "==> Disk image is already $NEW_LABEL"
  fi

  if [ "$NEED_YAML_SYNC" = 1 ]; then
    echo "==> Setting disk: $NEW_LABEL in lima.yaml"
    limactl edit "$VM" --tty=false --set ".disk = \"$NEW_LABEL\""
  fi
else
  echo "==> Disk image and lima.yaml are already $NEW_LABEL"
fi

# --- Grow the partition + filesystem inside the guest ------------------------
if [ "$STATUS" != "Running" ]; then
  echo "==> Starting $VM"
  limactl start --tty=false "$VM"
  LEFT_STOPPED=0
  # The SSH port can change across restarts — same refresh as `vm:resume`.
  "$DIR/inject-ssh-config.sh" "$VM"
fi

echo "==> Growing root filesystem"
limactl shell --workdir / "$VM" sudo bash -s <<'GUEST'
set -euo pipefail
src="$(findmnt -no SOURCE /)"                  # e.g. /dev/vda1
fstype="$(findmnt -no FSTYPE /)"
# sysfs nests a partition under its disk: .../block/vda/vda1
sys="$(readlink -f "/sys/class/block/$(basename "$src")")"
[ -e "$sys/partition" ] || { echo "root ($src) is not a plain partition; grow it by hand" >&2; exit 1; }
part="$(cat "$sys/partition")"
disk="/dev/$(basename "$(dirname "$sys")")"
# growpart exit codes: 0 = grown, 1 = NOCHANGE (already full size), 2+ = error
rc=0; growpart "$disk" "$part" || rc=$?
[ "$rc" -le 1 ] || exit "$rc"
case "$fstype" in
  ext2|ext3|ext4) resize2fs "$src" ;;
  xfs)            xfs_growfs / ;;
  *) echo "Don't know how to grow a $fstype root; partition is grown, do the filesystem by hand" >&2; exit 1 ;;
esac
GUEST

echo
limactl shell --workdir / "$VM" df -h / </dev/null

if [ "$WAS_RUNNING" = 0 ]; then
  echo
  echo "==> Stopping $VM again (it was stopped before)"
  limactl stop "$VM"
fi

trap - ERR
echo
echo "Done: $VM is now $NEW_LABEL."
