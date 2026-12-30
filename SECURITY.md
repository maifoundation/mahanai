# Security Policy & Threat Model

This document describes what MahanAI can access on your machine, what is and is not sandboxed, how credentials are stored, the real limits of plugin scanning, and how to report vulnerabilities privately.

## Threat Model

MahanAI is a local terminal coding agent that runs with **your operating-system user account's privileges**. Treat model output and any third-party plugins as untrusted input.

### What the agent can access

| Capability | Default behavior | Scope / boundary |
|---|---|---|
| **File tools** (`read_file`, `write_file`, `edit_file`, `append_file`, `list_directory`) | Prompts for approval per action (with inline diffs on edits); can be remembered per operation type via `[W]` | Runs on the host as your user. Can access paths your user can read/write (not restricted to the current directory by a kernel sandbox). |
| **Shell execution** (`run_command`) | Prompts for approval per command; normal command prefixes can be remembered, while `git`, `gh`, and high-risk patterns always prompt | Runs on the host via your shell unless `--sandbox docker` is enabled. |
| **Python REPL** (`python_repl`) | Prompts for approval before every run | Runs on the host using your Python interpreter; disabled when `--sandbox docker` is active. |
| **Web fetch & search** (`fetch_url`, `web_search`) | Outbound HTTP requests from your host | Exposed to prompt-injection content from remote web pages. |
| **Local gateway** (`mahanai --server`) | Binds to `127.0.0.1:8080` by default; optional `--api-key` bearer auth | Approval endpoints (`/api/approvals/*`) reject cross-origin `Origin` and non-loopback `Host` headers and omit CORS headers. Do not pass `--host 0.0.0.0` without `--api-key` and a trusted network. |
| **Optional extras** (`plugins`, `google`, `interact`) | **Off by default** — not imported or active unless explicitly enabled via `/extras enable <name>` or `MAHANAI_EXTRAS` | High-privilege integrations: arbitrary Python/shell execution (`.mmd` plugins), OAuth access to Google Workspace, or GUI mouse/keyboard/screenshot control. |

### What is and isn't sandboxed

- **By default, nothing is sandboxed.** Approval prompts are human-in-the-loop checkpoints, not a kernel isolation boundary.
- **Autonomous mode (`/auto on`)** skips interactive prompts for file operations and non-high-risk shell commands. Only use it in disposable environments or containers.
- **Optional Docker sandbox (`mahanai --sandbox docker`)** runs `run_command` inside a throw-away container with:
  - only the current working directory bind-mounted at `/workspace`
  - `--network none` (override via `MAHANAI_SANDBOX_NETWORK`)
  - `--cap-drop ALL`, `--security-opt no-new-privileges`, `--memory 1g`, `--pids-limit 256`
  - your host UID/GID on POSIX
  - `python_repl` disabled so code cannot escape to the host interpreter

  **Limits of `--sandbox docker`:**
  - It isolates **shell commands only**. File tools (`read_file`, `write_file`, `edit_file`) still execute directly on the host.
  - The mounted working directory is writable from inside the container, so a malicious command can still modify or corrupt files in that directory (including `.git/hooks`, build scripts, or `.mahanairc` that you might later run on the host).
  - Container isolation depends on your Docker daemon and host kernel; treat it as defense-in-depth, not a hard multi-tenant boundary.

## Credential Storage

- **Primary config file:**
  - Linux / macOS: `~/.config/mahanai/config.json` (overridable with `MAHANAI_CONFIG_DIR`)
  - Windows: `%APPDATA%\MahanAI\config.json`
- **File permissions:** On POSIX systems, MahanAI creates and updates `config.json`, `google_credentials.json` (when the optional `google` extra is used), and `.mahanai-plugin-signer.key` (when plugin signing is used) with mode **`0600`** (owner read/write only). On Windows, access relies on standard per-user `%APPDATA%` ACLs.
- **Storage format:** API keys and OAuth tokens are stored as plaintext JSON inside those `0600` files — MahanAI does not currently integrate with the OS keychain.
- **Local Ollama:** Requires no API key; a non-secret placeholder (`"ollama"`) is stored for OpenAI-compatible client compatibility.
- **Environment variables:** `MAHANAI_API_KEY`, `OLLAMA_HOST`, and `MAHANAI_APPROVAL_KEY` can be supplied via environment variables instead of writing secrets to disk.
- **Prompt data sent to providers:** Any files, diffs, or `/shell-history inject` lines you include in a session are sent to whichever model provider is active (keep sensitive repositories on a local Ollama model if data must stay on your machine).

## Plugin Security Notes (Optional `plugins` Extra)

The `.mmd` / `.mai` plugin system and store (`/store`, `/plugin-*`) are disabled by default. When you opt in via `/extras enable plugins`, MahanAI runs a scanner (`mahanai/plugin_security.py`), optional HMAC signature verification (`mahanai-signer`), and audit logging (`~/.config/mahanai/plugin-audit.log`).

> **Important:** Pattern and regex blocklists in `plugin_security.py` are **best-effort defense-in-depth, NOT a true security boundary**. A determined attacker can trivially evade static regex rules (via encoding, string concatenation, indirection, or embedded Python in `pytknwd(...)` / `python-intercept(...)`). Only install plugins whose full source you have read and from authors you trust.

### What the scanner flags (best-effort)

- **Blocked patterns (refused at load time):** obvious destructive or escalation patterns such as `rm -rf /`, `dd`, `mkfs`, `curl | bash`, `eval()`, `sudo`/`su`, `chmod 000`, `crontab`, `/etc/passwd`, `iptables`.
- **Warning patterns (require user approval):** network calls (`curl`, `wget`), permission/service changes (`chmod`, `useradd`, `systemctl`), plugins from third-party registries, and `pytknwd(...)` / `python-intercept(...)` blocks (which execute embedded Python directly).
- **`newdeftheme(...)` blocks** are parsed as `.mai` theme definitions rather than executed as code, but still originate from untrusted plugin input and should not be treated as a security boundary.

### Plugin signing and auditing

- **Signing (`mahanai-signer`):** Signs `.mmd` files with a local key at `~/.config/mahanai/.mahanai-plugin-signer.key` (`0600`) to detect accidental tampering after signing. Because keys are self-generated and not backed by a public PKI, a signature verifies integrity against a known key — not that a plugin is benign.
- **Audit log:** Plugin load/unload/block events are appended to `~/.config/mahanai/plugin-audit.log` and can be inspected with `/plugin-audit [limit]`.

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report vulnerabilities privately using one of:

1. **GitHub Private Vulnerability Reporting** (preferred): open a private advisory under the repository's **Security -> Advisories -> Report a vulnerability** tab.
2. **Email:** `security@mahancreate.dev`

Include:
- Affected version (`mahanai` version and Python/OS version)
- Clear description of the vulnerability and impact
- Minimal reproduction steps or proof-of-concept

We aim to acknowledge reports within 72 hours and coordinate a fix before public disclosure. Vulnerabilities inside third-party `.mmd` plugins should be reported to the plugin's author.
