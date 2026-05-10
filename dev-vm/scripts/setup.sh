#!/usr/bin/env bash
# One-time host setup:
#   1. Install host-side deps (delegates to install-deps.sh)
#   2. Capture git identity
#   3. Capture and validate GitHub PAT
#   4. Register host SSH key on GitHub
#   5. Enable systemd user lingering
set -euo pipefail

CONFIG_DIR="$HOME/.config/dev-vm"
mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# --- 1. Install host dependencies -------------------------------------------
echo "== Installing host dependencies =="
"$REPO_DIR/scripts/install-deps.sh"

# Re-export PATH so newly-installed binaries are visible
export PATH="$HOME/.local/bin:$PATH"

# --- 2. Git identity --------------------------------------------------------
echo
echo "== Git identity =="
GIT_NAME="$(git config --global user.name || true)"
GIT_EMAIL="$(git config --global user.email || true)"
if [ -z "$GIT_NAME" ]; then
  read -rp "Git user.name: " GIT_NAME
  git config --global user.name "$GIT_NAME"
fi
if [ -z "$GIT_EMAIL" ]; then
  read -rp "Git user.email: " GIT_EMAIL
  git config --global user.email "$GIT_EMAIL"
fi
echo "Identity: $GIT_NAME <$GIT_EMAIL>"

# --- 3. PAT capture ---------------------------------------------------------
echo
echo "== GitHub PAT =="
PAT=""
if [ -n "${GITHUB_PAT:-}" ]; then
  PAT="$GITHUB_PAT"
  echo "Using PAT from \$GITHUB_PAT"
elif [ "${1:-}" = "--pat-from-cmd" ] && [ -n "${2:-}" ]; then
  PAT="$(eval "$2")"
  echo "Loaded PAT from command"
else
  read -rsp "GitHub fine-grained PAT (input hidden): " PAT
  echo
fi
[ -z "$PAT" ] && { echo "No PAT provided" >&2; exit 1; }

# --- PAT validation ---------------------------------------------------------
HEADERS_FILE="$(mktemp)"
trap 'rm -f "$HEADERS_FILE"' EXIT

if ! curl -fsSL -H "Authorization: Bearer $PAT" -D "$HEADERS_FILE" \
        https://api.github.com/user > /tmp/dev-vm-user.json.$$; then
  echo "PAT validation failed (GET /user)" >&2
  rm -f /tmp/dev-vm-user.json.$$
  exit 1
fi
GH_LOGIN="$(jq -r .login < /tmp/dev-vm-user.json.$$)"
rm -f /tmp/dev-vm-user.json.$$
echo "PAT valid for: $GH_LOGIN"

SCOPES="$(grep -i '^x-oauth-scopes:' "$HEADERS_FILE" 2>/dev/null \
          | cut -d: -f2- | tr -d ' \r' || true)"

if [ -n "$SCOPES" ]; then
  echo "Classic PAT detected. Scopes: $SCOPES"
  for bad in delete_repo admin:org admin:repo_hook admin:enterprise admin:public_key site_admin; do
    if echo ",$SCOPES," | grep -q ",$bad,"; then
      echo "Refusing classic PAT — has dangerous scope: $bad" >&2
      exit 1
    fi
  done
else
  cat <<'EOF'

Fine-grained PAT detected. Confirm permissions match this checklist:

  Repository access: ONLY SELECT REPOSITORIES (never "All repositories")

  ENABLE:
    Contents             — Read and write
    Pull requests        — Read and write
    Issues               — Read and write
    Metadata             — Read (mandatory)
    Workflows            — Read and write (only if you edit .github/workflows)

  LEAVE AT "No access":
    Administration  (this gates delete_repo / transfers / visibility — critical)
    Secrets, Variables, Codespaces secrets, Dependabot secrets
    Webhooks, Deployments, Environments, Pages
    Code scanning alerts, Custom properties, Attestations

  Account permissions: ALL "No access"

  Org-owned repos: an org admin must approve the token before it works.

EOF
  read -rp "Does your PAT match this scoping? [y/N] " ans
  [ "$ans" = "y" ] || [ "$ans" = "Y" ] || { echo "Aborted."; exit 1; }
fi

# --- 4. PAT storage ---------------------------------------------------------
if command -v secret-tool >/dev/null 2>&1; then
  printf '%s' "$PAT" | secret-tool store --label='dev-vm GitHub PAT' \
    service dev-vm key github-pat
  echo "PAT stored in libsecret"
  PAT_LOCATION="libsecret"
else
  printf '%s' "$PAT" > "$CONFIG_DIR/pat"
  chmod 600 "$CONFIG_DIR/pat"
  echo "PAT stored at $CONFIG_DIR/pat (libsecret unavailable)"
  PAT_LOCATION="$CONFIG_DIR/pat"
fi

# --- 5. SSH key + GitHub registration ---------------------------------------
echo
echo "== SSH key =="
SSH_KEY="$HOME/.ssh/id_ed25519"
if [ ! -f "$SSH_KEY" ]; then
  echo "Generating ed25519 SSH key at $SSH_KEY"
  ssh-keygen -t ed25519 -f "$SSH_KEY" -N "" -C "dev-vm@$(hostname)"
fi

KEY_TITLE="dev-vm@$(hostname)"
PUBKEY="$(cat "${SSH_KEY}.pub")"

EXISTING="$(curl -fsSL -H "Authorization: Bearer $PAT" \
            https://api.github.com/user/keys \
            | jq -r ".[] | select(.title==\"$KEY_TITLE\") | .id" \
            || true)"

if [ -z "$EXISTING" ]; then
  PAYLOAD="$(jq -n --arg t "$KEY_TITLE" --arg k "$PUBKEY" '{title:$t, key:$k}')"
  if curl -fsSL -X POST \
       -H "Authorization: Bearer $PAT" \
       -H "Accept: application/vnd.github+json" \
       -d "$PAYLOAD" \
       https://api.github.com/user/keys >/dev/null; then
    echo "Registered SSH key '$KEY_TITLE' on GitHub"
  else
    echo "warning: could not register SSH key on GitHub. PAT may lack 'admin:public_key' (classic) or matching fine-grained permission. Continuing without — PAT-based git auth still works." >&2
  fi
else
  echo "SSH key '$KEY_TITLE' already registered on GitHub (id=$EXISTING)"
fi

# --- 6. systemd user lingering ----------------------------------------------
echo
echo "== systemd lingering =="
if loginctl show-user "$USER" 2>/dev/null | grep -q 'Linger=yes'; then
  echo "already enabled"
else
  if loginctl enable-linger "$USER" 2>/dev/null; then
    echo "enabled (port-forward services will survive logout)"
  else
    echo "warning: could not enable lingering — port forwards will only run while a login session exists" >&2
  fi
fi

# --- 7. Persist host config -------------------------------------------------
cat > "$CONFIG_DIR/config.yml" <<EOF
git_name: "$GIT_NAME"
git_email: "$GIT_EMAIL"
gh_login: "$GH_LOGIN"
ssh_key_title: "$KEY_TITLE"
pat_location: "$PAT_LOCATION"
EOF
chmod 600 "$CONFIG_DIR/config.yml"

cat <<EOF

== Setup complete ==
  GitHub user:    $GH_LOGIN
  Git identity:   $GIT_NAME <$GIT_EMAIL>
  SSH key title:  $KEY_TITLE
  PAT storage:    $PAT_LOCATION

Next:
  task vm:create -- mybox
EOF
