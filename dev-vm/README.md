# dev-vm

Disposable Linux VMs for LLM-driven development. Spin up an isolated Ubuntu VM preloaded with Claude Code (running with auto-approved permissions), `gh`, Python/`uv`, and your git identity. Tear down when you're done.

The VM is the blast radius. A narrowly-scoped fine-grained GitHub PAT bounds what can happen to your account. Inside that envelope, Claude runs in `bypassPermissions` mode without prompts.

## How it works

```
host (Linux/Mac)                            VM (Ubuntu via Lima/QEMU)
─────────────────                           ──────────────────────────
~/.config/dev-vm/                           user: dev
  config.yml         (git identity, etc)    sudo: NOPASSWD
  pat                (mode 0600 — or                 │
                      libsecret-stored)              ▼
~/.ssh/id_ed25519    ──registered──►       gh auth login --with-token
  (auto-generated)     on GitHub via PAT    (PAT piped via limactl shell stdin —
                                             never lands on host disk)
~/.ssh/config                                       │
  Host mybox  ──────►  limactl show-ssh ◄──────────▼
                                              gh auth setup-git
                                                    │
                                                    ▼
                                              git push https://github.com/...
                                              (HTTPS + PAT credential helper)
```

## Prerequisites

- Linux (Ubuntu/Debian/Fedora/Arch/openSUSE) or macOS (Apple Silicon or Intel)
- On **Linux**: `sudo` for the dependency install, and hardware virtualization enabled in BIOS (for KVM acceleration)
- On **macOS**: [Homebrew](https://brew.sh) — dependencies install through `brew` (no `sudo`); virtualization uses Apple's hypervisor, nothing to enable
- A GitHub fine-grained PAT (see [PAT scoping](#pat-scoping) below)

`./install.sh` handles everything else automatically: `task`, `limactl`, `qemu`, `jq`, `gettext` (envsubst), `git`, and a secret store — `libsecret` on Linux, the macOS **Keychain** on Mac.

## First-time setup

```bash
# 1. Bootstrap everything (task, lima, qemu, jq, gettext, secret store).
#    Works on Linux and macOS — sudo-prompts for system packages on Linux,
#    installs through Homebrew on macOS.
./install.sh
export PATH="$HOME/.local/bin:$PATH"   # if this is a fresh shell

# 2. Capture PAT, generate SSH key, register it on GitHub.
task vm:setup
```

`vm:setup` is interactive — it'll prompt for the PAT (input hidden), validate it against `GET /user`, and refuse classic tokens with dangerous scopes. For fine-grained PATs it prints a checklist and asks you to confirm.

PAT storage: the macOS **Keychain** on Mac, **libsecret** on Linux (`secret-tool`), else `~/.config/dev-vm/pat` (mode 0600). Override any of these per-invocation with `GITHUB_PAT=<token>`.

After `vm:setup`, `~/.ssh/id_ed25519.pub` is registered on your GitHub account titled `dev-vm@<hostname>`.

## Daily workflow

```bash
# Create a new VM (provisioning takes a few minutes the first time)
task vm:create -- mybox

# Tail provisioning logs in another terminal if you're curious
task vm:logs -- mybox

# Open VSCode connected via Remote-SSH
task vm:code -- mybox

# Or just SSH in
task vm:connect -- mybox

# Forward a web app port to the host
task vm:expose -- mybox 3000          # http://127.0.0.1:3000
task vm:expose -- mybox 3000:8080     # remap: VM:3000 -> host:8080
task vm:expose -- mybox 3000 --public # bind 0.0.0.0 (LAN-visible)
task vm:unexpose -- mybox 3000

# List all VMs and their forwarded ports
task vm:status

# Health check (PAT validity, gh auth in each VM, disk pressure)
task vm:doctor

# Pause to free RAM, resume later (state preserved on disk)
task vm:pause -- mybox
task vm:resume -- mybox

# Grow the disk when it fills up
task vm:resize -- mybox 80GiB

# Snapshot a stopped VM
task vm:pause -- mybox
task vm:snapshot -- mybox --tag before-experiment
task vm:restore -- mybox --tag before-experiment

# Nuke it
task vm:teardown -- mybox
```

Multiple VMs run side-by-side — `task vm:create -- experiments`, `task vm:create -- client-work`, etc. Each gets its own SSH config block, port-forward namespace, and Claude state.

## Customizing VM resources

Defaults: 4 CPU, 8 GiB RAM, 40 GiB disk, Ubuntu 24.04. Override per-VM:

```bash
VM_CPUS=8 VM_MEM=16GiB VM_DISK=80GiB task vm:create -- big-vm
```

Or persist defaults by copying `.env.example` to `.env` and editing it.

**Argument syntax:** the overrides are environment variables, so they go *before* `task`. Written after the task name (`task vm:create VM_CPUS=8 -- big-vm`) they are silently ignored and you get the defaults. Everything after `--` is passed through as positional arguments, starting with the VM name.

### Growing a disk

```bash
task vm:resize -- big-vm 120GiB
```

This stops the VM if it's running, grows the disk image, boots it to expand the root filesystem, then leaves it running or stopped as it was before. It only grows disks (never shrinks), and it refuses while the VM has snapshots because `qemu-img` can't resize those images (delete them first with `limactl snapshot delete <name> --tag <snap>`). Sizes are in GiB or TiB: `120`, `120GiB` and `1TiB` all work. Re-running with the same size is safe, and finishes a resize that was interrupted.

### Updating the Ubuntu image

`lima/template.yaml.tmpl` pins a dated Ubuntu build and its sha256 digests, so every VM starts from the same image and Lima reuses its cached download. To move to a newer build:

1. Pick a `release-YYYYMMDD` folder from <https://cloud-images.ubuntu.com/releases/24.04/>.
2. Get its digests:

   ```bash
   curl -sSL https://cloud-images.ubuntu.com/releases/24.04/release-YYYYMMDD/SHA256SUMS | grep -E 'server-cloudimg-(amd64|arm64)\.img$'
   ```

3. Update the date and digest for both architectures in the template.

Changing `IMAGE` to another Ubuntu version needs the same edit, because the date and digests belong to 24.04. Existing VMs aren't affected.

## All commands

| Command | What it does |
|---|---|
| `task vm:install-deps` | Install host packages (qemu, lima, task, jq, ...) |
| `task vm:setup` | One-time: deps + PAT + SSH key registration |
| `task vm:create -- <name>` | Launch and provision a new VM |
| `task vm:teardown -- <name>` | Stop and delete a VM |
| `task vm:pause -- <name>` | Suspend (state preserved) |
| `task vm:resume -- <name>` | Resume from suspend (refuses names that don't exist) |
| `task vm:connect -- <name>` | SSH in |
| `task vm:code -- <name>` | Open VSCode Remote-SSH |
| `task vm:status [-- <name>]` | List all VMs, or detail for one |
| `task vm:logs -- <name>` | Tail cloud-init/provision logs |
| `task vm:resize -- <name> <size>` | Grow a VM's disk (e.g. `80GiB`) |
| `task vm:doctor` | Health checks across all VMs |
| `task vm:snapshot -- <name> --tag <snap>` | Snapshot a stopped VM |
| `task vm:restore -- <name> --tag <snap>` | Restore from snapshot |
| `task vm:expose -- <name> <port>` | Forward a port to the host |
| `task vm:unexpose -- <name> <port>` | Tear down a forward |
| `task vm:ports` | List all active forwards |

## What's preinstalled in each VM

- `git`, `gh` (GitHub CLI, pre-authenticated with your PAT)
- Claude Code (via the native installer at `~/.local/bin`, symlinked onto the system PATH, set to `bypassPermissions` mode)
- Python 3 + `uv` (in `~/.local`)
- `jq`, `ripgrep`, `fd-find`, `tmux`, `curl`, `build-essential`, `unzip`
- Pinned GitHub SSH host keys at `~/.ssh/known_hosts` (no TOFU)
- Your git identity baked into `~/.gitconfig`

Node.js is **not** installed by default. Uncomment the relevant block in `lima/template.yaml.tmpl` if you do JS/TS work.

## Auth model

**Inside the VM:**
- HTTPS git operations (`git clone https://github.com/...`) authenticate via `gh`'s credential helper using the PAT
- `gh` CLI is logged in as the PAT's owner — `gh pr create`, `gh issue list`, etc. work out of the box
- The PAT is stored in `~/.config/gh/hosts.yml` (mode 0600) inside the VM

**Host SSH (host → VM):** Lima's per-VM key, managed automatically. The `Host` block in `~/.ssh/config` is generated from `limactl show-ssh`.

**SSH agent forwarding is disabled.** Your host SSH keys never enter the VM. The PAT is the canonical auth path.

## PAT scoping

Use a **fine-grained** PAT (not classic). The single biggest safety control in this whole setup.

**Repository access:** "Only select repositories." Never "All repositories."

**Enable:**
- Contents: Read and write
- Pull requests: Read and write
- Issues: Read and write
- Metadata: Read (mandatory)
- Workflows: Read and write *(only if you edit `.github/workflows/`)*

**Leave at "No access":**
- Administration *(this is what gates `delete_repo` — critical)*
- Secrets, Variables, Codespaces secrets, Dependabot secrets
- Webhooks, Deployments, Environments, Pages
- Code scanning, Custom properties, Attestations

**Account permissions:** all "No access."

**Org-owned repos:** an org admin must approve the PAT after you create it. Until they do, calls return 404.

**Expiration:** 30–90 days. To rotate: `task vm:setup` (re-enter the new PAT), then re-provision each running VM you want to keep current with `task lima:provision-pat -- <name>` (or `gh auth refresh` inside them). A missing or expired PAT no longer fails `task vm:create` — the VM still comes up; auth is just skipped until you re-provision.

## Security model — what's bounded, what isn't

**Bounded by the VM (kernel boundary, hypervisor isolation):**
- Filesystem damage. `rm -rf /` inside the VM destroys the VM, not your laptop.
- Process state, package installs, environment

**Bounded by the PAT scope:**
- Worst case on GitHub: bad commits pushed to a branch in an allowed repo. Recoverable from `git reflog` or a clean checkout.
- Cannot delete repos, exfiltrate org secrets, or touch repos outside the allowlist.

**Not bounded — be careful:**
- **Network egress.** The VM can reach any URL. If this matters, run the VM behind a proxy or block egress at the host firewall (`nftables`/`iptables`). See [Anthropic's devcontainer firewall](https://github.com/anthropics/claude-code/tree/main/.devcontainer) for prior art.
- **Cloud credentials.** Don't `scp` AWS/GCP/etc. keys into the VM and then hand the keyboard to an agent. Use per-project, narrowly-scoped credentials.
- **Mounts.** `mounts: []` in the Lima template means no host filesystem is exposed. If you add a mount, that's now in scope for any VM-side process.

**Hard circuit breakers** still trigger even in `bypassPermissions` mode (Claude prompts on `rm -rf /`, `rm -rf ~`, etc.). It's "no friction on routine calls," not "all sanity off."

If you want some friction back, switch the mode in `lima/template.yaml.tmpl`:

```json
{ "permissions": { "defaultMode": "auto" } }
```

`auto` uses a Sonnet classifier to decide what needs confirmation. Saner default for higher-stakes work.

## File layout

```
dev-vm/
├── install.sh                one-shot bootstrap (Linux + macOS)
├── Taskfile.yml              top-level entrypoints
├── tasks/lima.yml            backend-specific subtasks
├── lima/
│   ├── template.yaml.tmpl    Lima VM config (envsubst-rendered per VM)
│   └── github-known-hosts    pinned SSH fingerprints
├── scripts/
│   ├── lib.sh                shared helpers: OS detection + PAT store/lookup
│   ├── install-deps.sh       host dependency installer (apt/dnf/pacman/zypper/brew)
│   ├── setup.sh              PAT capture, SSH key registration
│   ├── render-template.sh    envsubst the Lima YAML
│   ├── provision-pat.sh      pipe PAT into running VM via limactl shell
│   ├── inject-ssh-config.sh  manage ~/.ssh/config Host block per VM
│   ├── forward-port.sh       ssh -L supervised by systemd (Linux) / launchd (macOS)
│   ├── unforward-port.sh
│   ├── resize-disk.sh        grow a VM's root disk + filesystem
│   ├── status.sh             multi-VM table
│   └── doctor.sh             health checks
├── .env.example              VM_CPUS / VM_MEM / VM_DISK / IMAGE defaults
└── plan.md                   architecture & decisions
```

Host state created by `vm:setup` lives at `~/.config/dev-vm/`.

## Troubleshooting

**`task vm:create` hangs at "starting"** — first boot downloads the Ubuntu cloud image (~600MB) and runs apt. Check `task vm:logs -- <name>` in another terminal.

**`task vm:create` fails with a digest mismatch or a 404 on the image** — the Ubuntu version, build date and digests in `lima/template.yaml.tmpl` don't match each other. See [Updating the Ubuntu image](#updating-the-ubuntu-image).

**`limactl start` fails with KVM permission denied** — `sudo usermod -aG kvm $USER`, then log out and back in. Without KVM, Lima falls back to slow software emulation but should still work.

**`gh` returns 404 on org-owned repos** — org admin hasn't approved your fine-grained PAT yet. Check the PAT's status on GitHub.

**Port forward died after logout** — *Linux:* `loginctl enable-linger $USER` (or re-run `task vm:setup`). *macOS:* launchd LaunchAgents only run while you're logged in — re-run `task vm:expose -- <name> <port>` after logging back in.

**VSCode Remote-SSH can't find host** — the Host alias is in `~/.ssh/config`, but only after `vm:create` finishes. Try `task vm:status -- <name>` to confirm the VM is running, then `task vm:resume -- <name>` to refresh the SSH config block.

**Claude Code didn't install** — the native installer (`claude.ai/install.sh`) probably hit a network error. Check `task vm:logs -- <name>`, then re-run it inside the VM: `curl -fsSL https://claude.ai/install.sh | bash`.

## Architecture decisions

See [plan.md](./plan.md) for the rationale behind:

- Lima vs Multipass vs devcontainers vs Codespaces
- Why a VM instead of a container
- The PAT-as-blast-radius model
- Why `bypassPermissions` is safe inside this envelope
- What's deliberately out of scope (GPU passthrough, network egress firewalling, one-PAT-per-VM)
