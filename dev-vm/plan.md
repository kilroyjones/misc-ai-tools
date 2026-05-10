# Dev VM Environment — Plan

A Taskfile-driven workflow for spinning up disposable Linux VMs preloaded for LLM dev work, with SSH, VSCode Remote, port forwarding, and host-managed GitHub auth.

## Goals

- One-command lifecycle: `task vm:create | teardown | pause | resume | connect | code`
- Multi-VM: run several named VMs concurrently; `vm:status` shows them all
- Preinstalled: Python (with `uv`), `git`, `gh` CLI, Claude Code CLI, common build tools
- Host owns GitHub auth — a single fine-grained PAT is stored once on the host (`vm:setup`) and injected into every VM at create time. Tokens never persist on host disk in plaintext beyond the secret store; inside the VM they live only in `gh`'s credential store (mode 0600).
- Reuses host git identity (`user.name` / `user.email`)
- Easy port exposure so a web app on `:3000` in the VM is reachable on the host
- Works on a Linux host (Ubuntu/Debian/Fedora/Arch) and Mac
- **Claude Code runs in YOLO mode inside the VM.** The VM is the blast radius for filesystem actions, and a narrowly scoped PAT is the blast radius for GitHub. Together this means no permission prompts inside the VM without the risk of an agent nuking your home dir or deleting repos.

## Why a VM and not a container or Codespaces?

Worth addressing up front since this plan deliberately picks the heaviest option.

- **Devcontainers / Dev Containers CLI**: lighter, faster, share the host kernel. Anthropic ships an official devcontainer for Claude Code with a host-firewall script. The catch for *this* use case: container escape lands directly on the host. With Claude in `bypassPermissions` mode, "agent runs untrusted code" is the explicit threat model, and a real kernel boundary (hypervisor) is meaningfully stronger than namespaces. We pay setup cost once for that boundary.
- **GitHub Codespaces**: cloud-hosted devcontainers with auth pre-wired. Strictly easier to set up than this plan if you accept the tradeoffs: monthly cost, online-only, your code/data on GitHub infra, less hardware control. If those are fine, use Codespaces and stop reading.
- **This plan's value prop**: local, free, offline-capable, your hardware, real isolation, multiple parallel VMs.

## Task runner: `task` works on Linux

`task` (go-task, https://taskfile.dev) is a single Go binary that runs identically on Linux, Mac, and Windows. Recommended Linux install:

- `curl -sL https://taskfile.dev/install.sh | sh -s -- -d -b ~/.local/bin` — universal, no sudo, no daemon. **Default recommendation.**
- `brew install go-task` — also works on Linux via Homebrew.
- AUR `go-task-bin` on Arch.
- (Avoid the snap; it adds the snap daemon for no benefit.)

Sticking with Taskfile keeps parity with your Mac setup. `just` is a fine alternative but offers no advantage over `task` for this project.

## VM technology choice

**Recommendation: Multipass** as the primary backend, with **Lima** as a documented alternative behind a backend flag.

Multipass:
- Purpose-built for "give me an Ubuntu dev VM," cleanest CLI ergonomics
- First-class cloud-init support
- `multipass launch / shell / mount / stop / start / delete / snapshot` map cleanly to our task names
- Native multi-instance via `multipass list`
- Snapshots **are** supported on Linux as of Multipass 1.13 (2024); use `multipass snapshot <vm>` / `multipass restore <vm>.<snap>` (instance must be stopped)
- Caveats:
  - **Snap-only on Linux** (no apt/dnf packages from Canonical)
  - On Linux only the `qemu` driver is supported (libvirt/lxd drivers were removed in 1.16)
  - Mounts are **sshfs**, not 9p/virtiofs — fine for small trees, slow for large `node_modules`
  - Recurring AppArmor friction on Ubuntu 24.04+ (especially affecting mounts); see Troubleshooting below

Lima (alternative, worth considering):
- Supports many guest distros (Alpine/Arch/Debian/Fedora/openSUSE/Rocky/Ubuntu) — Multipass is Ubuntu-only
- Built-in automatic port forwarding (Multipass needs manual)
- No root daemon
- Cross-arch (run x86 VMs on ARM hosts)
- CLI is slightly less ergonomic; lifecycle commands are less polished

The Taskfile is structured so the backend is swappable behind a `BACKEND` variable (default `multipass`).

(Alternative: standalone `libvirt + QEMU/KVM + cloud-init` — for users who want max control, GPU passthrough, or to avoid snap entirely. Higher setup cost.)

## Repository layout

```
dev-vm/
├── Taskfile.yml                     # top-level entrypoints
├── tasks/
│   ├── multipass.yml                # backend-specific tasks
│   ├── lima.yml                     # alt backend
│   └── libvirt.yml                  # alt backend
├── cloud-init/
│   ├── user-data.yml.tmpl           # provisioning template
│   ├── github-known-hosts           # pre-baked GitHub SSH host keys
│   └── meta-data.yml
├── scripts/
│   ├── setup.sh                     # one-time host setup (PAT, ssh key, gh login, linger)
│   ├── render-cloud-init.sh         # interpolates secrets/config into user-data via envsubst
│   ├── inject-ssh-config.sh         # writes ~/.ssh/config Host entry on host
│   ├── forward-port.sh              # adds an SSH -L tunnel via systemd --user unit
│   ├── unforward-port.sh
│   ├── status.sh                    # multi-VM status table
│   ├── logs.sh                      # tail cloud-init-output.log for a VM
│   └── doctor.sh                    # health checks: gh auth, disk, PAT expiry
├── .env.example                     # default VM_CPUS, VM_MEM, VM_DISK, IMAGE
└── plan.md
```

Host-side state (created by `vm:setup`):

```
~/.config/dev-vm/
├── config.yml          # git identity, default resources, registered VM names
└── pat                 # GitHub PAT, mode 0600 — only if libsecret unavailable
```

## `vm:setup` — one-time host bootstrap

Goal: capture everything the VMs will need so subsequent `vm:create` calls are non-interactive.

Steps:

1. **Create `~/.config/dev-vm/`** with `chmod 700`.
2. **Capture git identity.** Read `git config --global user.name` / `user.email`; if missing, prompt and write back to host gitconfig.
3. **Capture GitHub PAT.** Three modes, in priority order:
   - `--pat-from-env` — read `$GITHUB_PAT`
   - `--pat-from-cmd "<cmd>"` — run a command (e.g., `op read op://Personal/GitHub/PAT`) — preferred for users with a password manager CLI
   - Interactive prompt (hidden input)
   Validate by calling `GET https://api.github.com/user`; refuse on 401.
   For **classic PATs**, parse `X-OAuth-Scopes` and refuse if `delete_repo`, `admin:org`, `admin:repo_hook`, or `admin:enterprise` are present.
   For **fine-grained PATs**, programmatic scope introspection isn't reliable. Print the required-permissions checklist (see "PAT scoping" below) and have the user confirm. Trust but verify.
   Store via:
   - `secret-tool store --label='dev-vm GitHub PAT' service dev-vm key github-pat` (libsecret), or
   - `~/.config/dev-vm/pat` with mode 0600 if libsecret unavailable.
4. **Register the host's SSH key on GitHub.** Generate `~/.ssh/id_ed25519` if missing, then `POST /user/keys` with the PAT (title `dev-vm@<hostname>`). Idempotent — skip if already present.
5. **Enable systemd user lingering.** `loginctl enable-linger $USER` so the per-port `--user` services (set up by `vm:expose`) survive logout/reboot. Without this they only run while a login session exists.
6. **Verify** with `gh auth login --with-token < pat` and `gh auth status` on the host. Print "Setup complete" with a summary.

Re-running `vm:setup` is safe and re-validates everything.

## Provisioning (cloud-init user-data)

Rendered from a template at `vm:create` time via `envsubst` (no bash regex over secrets). The rendered file is passed to `multipass launch --cloud-init -` via stdin.

```yaml
#cloud-config
hostname: ${VM_NAME}
users:
  - name: dev
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - ${HOST_SSH_PUBKEY}            # host's id_ed25519.pub — for `ssh dev@<vm>`

package_update: true
package_upgrade: false                # keep create fast; let user opt in
packages:
  - git
  - curl
  - ca-certificates
  - build-essential
  - python3
  - python3-venv
  - python3-pip
  - jq
  - ripgrep
  - fd-find
  - tmux

write_files:
  # gitconfig deferred until after user creation; do NOT set credential helper
  # here — `gh auth setup-git` will own that line.
  - path: /home/dev/.gitconfig
    owner: dev:dev
    defer: true
    content: |
      [user]
        name = ${HOST_GIT_NAME}
        email = ${HOST_GIT_EMAIL}
      [init]
        defaultBranch = main

  # Pre-baked GitHub SSH host keys — avoid TOFU at boot time.
  - path: /home/dev/.ssh/known_hosts
    owner: dev:dev
    defer: true
    permissions: '0644'
    content: |
      # Pinned from https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
      github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl
      github.com ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=

  # Claude Code in YOLO mode. The VM is the blast radius.
  - path: /home/dev/.claude/settings.json
    owner: dev:dev
    defer: true
    permissions: '0600'
    content: |
      {
        "permissions": {
          "defaultMode": "bypassPermissions"
        },
        "includeCoAuthoredBy": true
      }

  # PAT for one-shot consumption by `gh auth login`. Removed in runcmd.
  - path: /root/.gh-token
    permissions: '0600'
    content: '${GITHUB_PAT}'

runcmd:
  # GitHub CLI from official apt repo
  - install -d -m 0755 /etc/apt/keyrings
  - curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg
  - chmod a+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  - echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list

  # Claude Code from official Anthropic apt repo (preferred over npm path)
  - curl -fsSL https://downloads.claude.ai/keys/claude-code.asc -o /etc/apt/keyrings/claude-code.asc
  - echo "deb [signed-by=/etc/apt/keyrings/claude-code.asc] https://downloads.claude.ai/claude-code/apt/stable stable main" > /etc/apt/sources.list.d/claude-code.list

  - apt-get update
  - apt-get install -y gh claude-code

  # Authenticate gh as dev using the host PAT, then wire it into git, then remove the token file.
  - sudo -u dev bash -lc 'gh auth login --with-token < /root/.gh-token'
  - sudo -u dev bash -lc 'gh auth setup-git'
  - rm -f /root/.gh-token

  # uv (fast Python toolchain)
  - sudo -u dev bash -lc 'curl -LsSf https://astral.sh/uv/install.sh | sh'

  # (Optional) Node.js for projects that need it. Skip by default to keep VMs lean —
  # uncomment if you do JS/TS work in the VM.
  # - curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
  # - apt-get install -y nodejs
```

After cloud-init finishes:
- HTTPS git operations auth via `gh`'s credential helper using the PAT.
- `gh` CLI is logged in as `dev` — `gh pr create`, `gh issue list`, etc. work out of the box.
- The token file is gone; the PAT lives only in `~/.config/gh/hosts.yml` (0600).
- Claude Code is on the apt-managed channel and updates with `apt upgrade`.

Notes on the install path:
- We use the **Anthropic apt repo** (the now-recommended path) instead of `npm i -g @anthropic-ai/claude-code`. This drops the entire Node.js bootstrap, signs the install, and integrates with system updates.
- We do not enable SSH agent forwarding by default. The PAT is the canonical git auth path. (Agent forwarding remains available via `~/.ssh/config` if desired.)

## Caveat: PAT does briefly land on host disk

Multipass's QEMU driver passes user-data through a generated NoCloud seed ISO under `/var/snap/multipass/common/data/multipassd/vault/instances/<vm>/`. The PAT is in that ISO until the VM has consumed it.

Mitigations baked into `vm:create`:
- After `cloud-init status --wait` returns, immediately call `multipass exec <vm> -- sudo cloud-init clean --logs --seed` and then re-stat the seed ISO on the host. (Best-effort — the file may already have been read by Multipass and cleaned up at runtime.)
- Document the residue plainly. The threat is "host has root + cold disk forensics access," which is well outside the threat model. The PAT is also rotation-friendly (re-run `vm:setup`).

If this is unacceptable: switch to a "launch with no PAT, push token via `multipass exec` after boot" flow, where the PAT only ever travels through the running VM's stdin. Tradeoff: more complex create script, longer wall-clock time, but no host-disk exposure. Recommend deferring this until someone actually needs it.

## Claude Code in YOLO mode — what's actually safe

`bypassPermissions` mode auto-allows every tool call (Bash, Edit, Write, WebFetch, etc.) — equivalent to launching with `--dangerously-skip-permissions`. Setting it in `settings.json` makes it sticky.

**Hard circuit breakers that still prompt** even in bypass mode:
- `rm -rf /`
- `rm -rf ~`
- A few other catastrophic patterns

So `bypassPermissions` is "don't bug me on every Bash call," not "I have signed away all sanity." Good.

**Alternative mode worth knowing:** `auto` (research preview) uses a Sonnet classifier to decide which calls need confirmation. Saner default than full bypass for users who want some friction on dangerous-looking calls. Set it the same way:

```json
{ "permissions": { "defaultMode": "auto" } }
```

**What's actually safe because of the VM + PAT layering:**
- Filesystem damage is bounded by the VM. `rm -rf /` inside the VM destroys the VM, not your laptop.
- Git damage is bounded by the PAT. With the scoping below, the worst Claude can do is push bad commits to a branch in an allowed repo — recoverable via `git reflog` or force-push from a clean checkout. It cannot delete repos, leak org secrets, or touch repos outside the allowlist.

**What's not bounded:**
- Network egress: the VM can hit any URL. If you care, run the VM behind a proxy or block egress at the host firewall. See `nftables`/`iptables` or Anthropic's own devcontainer firewall script (https://github.com/anthropics/claude-code/tree/main/.devcontainer) for prior art. Out of scope for v1.
- Cloud credentials, API keys, etc. that you `scp` into the VM or set as env vars. Don't put a high-privilege key in the VM and then hand the keyboard to an agent. Use per-project, scoped credentials.
- Shared mounts (`multipass mount $PWD VM:/home/dev/host`) — anything the VM can write to on the host is in scope. Use mounts deliberately.

## PAT scoping (required, not optional)

The PAT is what stands between an LLM and your GitHub account. Use a **fine-grained PAT**, not a classic token.

**Repository access:** "Only select repositories" — list the specific repos you want the VM to touch. Never "All repositories."

**Org-owned repos:** if any selected repo is owned by an org, the org admin must approve the token after creation. The token shows as "Pending" until they do. Common gotcha for first-time fine-grained PAT users.

**Repository permissions to ENABLE:**
- Contents: Read and write (clone/push)
- Pull requests: Read and write
- Issues: Read and write
- Metadata: Read (mandatory, auto-set)
- Workflows: Read and write — only if you need to edit `.github/workflows/`

**Repository permissions to LEAVE AT "No access":**
- Administration → gates `delete_repo`, transfers, visibility changes. Critical.
- Secrets, Variables, Codespaces secrets, Dependabot secrets → reading these gives an agent your CI secrets
- Webhooks
- Deployments, Environments
- Pages
- Code scanning alerts / security events
- Custom properties
- Attestations

**Account permissions:** all "No access." None should be needed.

**Expiration:** 30–90 days. Rotation is one `vm:setup` re-run plus `vm:doctor` to flag VMs whose internal `gh` token will need refreshing.

`vm:setup` enforces what it can: rejects classic tokens with `delete_repo` / `admin:*` scopes; for fine-grained tokens, prints the checklist and asks for confirmation. Programmatic enforcement of fine-grained scope is fragile and we don't pretend otherwise.

## SSH setup

At end of `vm:create`:

1. Wait for cloud-init: `multipass exec $VM_NAME -- cloud-init status --wait`
2. Resolve the VM IP: `multipass info $VM_NAME --format json | jq -r '.info[].ipv4[0]'`
3. Append/update a `Host` entry in `~/.ssh/config` (idempotent — managed block delimited by per-VM markers):

```
# >>> dev-vm:VM_NAME >>>
Host VM_NAME
    HostName 10.x.x.x
    User dev
    IdentityFile ~/.ssh/id_ed25519
    StrictHostKeyChecking accept-new
    CheckHostIP no
    UserKnownHostsFile ~/.ssh/known_hosts.dev-vm
    ServerAliveInterval 30
# <<< dev-vm:VM_NAME <<<
```

`CheckHostIP no` accommodates Multipass VMs that change IP across reboots without invalidating known-hosts entries. Each VM gets its own marker block; teardown removes only that block.

## Multi-VM support

`VM_NAME` is required for stateful commands and accepted via `CLI_ARGS` (positional after `--`). Resource overrides go as task vars **before** `--`, since anything after `--` is treated as positional args, not env overrides:

```
task vm:create VM_CPUS=8 VM_MEM=16G -- llm-experiments
```

Or set env vars before the command:

```
VM_CPUS=8 VM_MEM=16G task vm:create -- llm-experiments
```

Each VM has independent resource settings, defaulting from `.env`. Host-side registry: `vm:create` appends the name to `~/.config/dev-vm/config.yml` so `vm:status` (no arg) can list every VM this tool created and show:

```
NAME             STATE      IP            CPUS  MEM    DISK   UPTIME    FORWARDED PORTS
dev              Running    10.221.45.2   4     8G     40G    2h 14m    3000→3000
llm-experiments  Stopped    —             8     16G    80G    —         —
scratch          Suspended  —             4     8G     40G    —         —
```

`vm:status -- <name>` shows detailed info for one VM. Implementation: shell out to `multipass list --format json` and join with the registry + `systemctl --user list-units 'dev-vm-port-*'`.

## Taskfile commands

```yaml
version: '3'
dotenv: ['.env']
vars:
  VM_CPUS: '{{.VM_CPUS | default "4"}}'
  VM_MEM:  '{{.VM_MEM  | default "8G"}}'
  VM_DISK: '{{.VM_DISK | default "40G"}}'
  IMAGE:   '{{.IMAGE   | default "24.04"}}'
  BACKEND: '{{.BACKEND | default "multipass"}}'

includes:
  mp: ./tasks/multipass.yml

tasks:
  vm:setup:
    desc: One-time host setup — capture GitHub PAT, register SSH key on GitHub, enable lingering
    cmds: [./scripts/setup.sh]

  vm:create:
    desc: 'Launch and provision a VM. Usage: task vm:create [VM_CPUS=N ...] -- <name>'
    preconditions:
      - sh: test -f ~/.config/dev-vm/config.yml
        msg: 'Run `task vm:setup` first.'
    cmds:
      - task: mp:render-cloud-init
      - task: mp:launch
      - task: mp:wait-ready
      - task: mp:write-ssh-config
      - task: mp:register-vm
      - task: mp:scrub-seed             # best-effort PAT-on-disk mitigation

  vm:teardown:
    desc: 'Stop and delete a VM (purges disk). Usage: task vm:teardown -- <name>'
    cmds:
      - multipass delete {{.CLI_ARGS}} --purge
      - multipass purge
      - ./scripts/inject-ssh-config.sh --remove {{.CLI_ARGS}}
      - task: mp:unregister-vm

  vm:pause:
    desc: 'Suspend a VM. Usage: task vm:pause -- <name>'
    cmds: [multipass suspend {{.CLI_ARGS}}]

  vm:resume:
    desc: 'Resume a VM. Usage: task vm:resume -- <name>'
    cmds:
      - multipass start {{.CLI_ARGS}}
      - task: mp:write-ssh-config

  vm:connect:
    desc: 'SSH into a VM. Usage: task vm:connect -- <name>'
    cmds: [ssh {{.CLI_ARGS}}]

  vm:code:
    desc: 'Open VSCode against a VM. Usage: task vm:code -- <name>'
    cmds: [code --remote ssh-remote+{{.CLI_ARGS}} /home/dev]

  vm:status:
    desc: 'Show all dev-vm VMs (no arg) or one. Usage: task vm:status [-- <name>]'
    cmds: [./scripts/status.sh {{.CLI_ARGS}}]

  vm:logs:
    desc: 'Tail cloud-init logs for a VM (debugging first-boot). Usage: task vm:logs -- <name>'
    cmds:
      - multipass exec {{.CLI_ARGS}} -- sudo tail -f /var/log/cloud-init-output.log

  vm:doctor:
    desc: 'Health checks for all VMs (gh auth, disk, PAT expiry). Usage: task vm:doctor'
    cmds: [./scripts/doctor.sh]

  vm:snapshot:
    desc: 'Snapshot a stopped VM. Usage: task vm:snapshot -- <name> [snap-name]'
    cmds: [multipass snapshot {{.CLI_ARGS}}]

  vm:restore:
    desc: 'Restore a VM from a snapshot. Usage: task vm:restore -- <name>.<snap>'
    cmds: [multipass restore {{.CLI_ARGS}}]

  vm:expose:
    desc: 'Forward a VM port to host. Usage: task vm:expose -- <name> 3000[:8080]'
    cmds: [./scripts/forward-port.sh {{.CLI_ARGS}}]

  vm:unexpose:
    desc: 'Tear down a forwarded port. Usage: task vm:unexpose -- <name> 3000'
    cmds: [./scripts/unforward-port.sh {{.CLI_ARGS}}]

  vm:ports:
    desc: List active port forwards (all VMs)
    cmds: [systemctl --user list-units 'dev-vm-port-*']
```

## Port forwarding

Two layers, depending on use case:

**1. VSCode (automatic):** Remote-SSH auto-forwards any port a process binds inside the VM. Open `:3000` in the host browser, VSCode tunnels it. Handles the 90% case.

**2. Standalone tunnels (`vm:expose`):** For when VSCode isn't open, or you want stable access from other host tools.

Implementation: `forward-port.sh` writes a transient systemd `--user` unit named `dev-vm-port-<vm>-<port>.service`:

```
ssh -N -L 127.0.0.1:HOST_PORT:localhost:VM_PORT VM_NAME
```

Then `systemctl --user start <unit>`. Encoding the VM name into the unit name lets multiple VMs forward the same internal port to different host ports cleanly.

Requires `loginctl enable-linger $USER` (set up by `vm:setup`) so units survive logout/reboot.

This:
- Survives terminal close
- Restarts on failure
- Cleans up via `vm:unexpose` (stops + disables the unit)
- Listens on `0.0.0.0` only when explicitly requested via flag

Avoid `iptables` / `multipass`-level NAT — SSH tunnels are reversible, per-user, and don't require root.

## File sharing

Two options:

- **`multipass mount $PWD VM_NAME:/home/dev/host`** — host directory appears in the VM via **sshfs** (not 9p/virtiofs). Fine for small trees; expect noticeable slowness for large repos with lots of small files (`node_modules`, `git status` on big histories).
- **VSCode Remote-SSH** — work happens on VM disk; no mount needed. Default for speed.

## Troubleshooting / known gotchas

- **AppArmor on Ubuntu 24.04+**: recurring breakage with `multipass mount` (sshfs denials, ptrace, etc.). If mounts fail mysteriously, check `dmesg | grep DENIED` and `journalctl -u apparmor`. Pinning Multipass to a known-good snap channel may help.
- **Multipass is snap-only on Linux**: no apt/dnf packages from Canonical. If you object to snap on principle, use the libvirt or Lima backend.
- **VM IP changes on resume**: `vm:resume` re-runs `mp:write-ssh-config` to handle this; `CheckHostIP no` in the SSH config block prevents known-hosts churn.
- **Cloud-init failed silently**: run `task vm:logs -- <name>`, look for the failing module. Common culprits: apt mirror down, npm registry down, network not yet up when `runcmd` runs.
- **`gh` sees fewer repos than expected**: fine-grained PATs are scoped to specific repos. `gh repo list` will only show those. `gh issue list --search "org:foo"` will silently miss repos. Working as intended; rotate the PAT to widen scope if needed.
- **Org-owned repo PAT pending**: if an org admin hasn't approved the fine-grained PAT yet, `gh` calls return 404 on those repos. `vm:setup` validation will catch this if the PAT is fully pending; partial approval is harder to detect.

## Implementation order

1. Skeleton: `Taskfile.yml`, `.env.example`, `cloud-init/user-data.yml.tmpl`, pinned `github-known-hosts`
2. `vm:setup` — PAT capture, scope validation, GitHub key registration, `loginctl enable-linger`
3. `vm:create` + `vm:teardown` end-to-end with PAT-based gh auth via apt-installed Claude Code
4. `vm:logs` early — debugging tool you'll use constantly during steps 2–3
5. `inject-ssh-config.sh` + `vm:connect` + `vm:code`
6. Multi-VM polish: positional VM names, registry, `vm:status` table
7. `vm:pause` / `vm:resume` (handle IP change on resume)
8. `vm:expose` / `vm:unexpose` / `vm:ports` via per-VM systemd user units
9. `vm:snapshot` / `vm:restore`
10. `vm:doctor` — gh auth status across VMs, disk pressure, PAT expiry warnings
11. README, `--help` text
12. (Optional) Lima backend behind `BACKEND=lima`
13. (Optional) libvirt backend behind `BACKEND=libvirt`

## Out of scope for v1 (explicit non-goals)

- **GPU passthrough**: libvirt + VFIO is the path; Multipass can't do it.
- **Network egress firewalling**: per-VM netns or host nftables rules. Recommend starting with Anthropic's devcontainer firewall script as a reference if/when needed.
- **One-PAT-per-VM isolation**: design supports a single shared PAT. If you want one PAT per VM (better blast-radius isolation), that's a v2 conversation.
- **MCP server provisioning**: if Claude Code uses MCP servers, those need their own config in `~/.claude/`. Add as needed; not part of the base image.
- **Per-project `CLAUDE.md` baseline**: optional `/home/dev/.claude/CLAUDE.md` template could be shipped via cloud-init; deferred until you have a baseline you actually want.
