<div align="center">

<img width="700" height="300" alt="MahanAI" src="https://github.com/user-attachments/assets/fc20edd6-601f-4740-9ac2-e2db61c8f49f" />

# MahanAI

[![PyPI version](https://img.shields.io/pypi/v/mahanai?color=blueviolet)](https://pypi.org/project/mahanai/)
[![Python](https://img.shields.io/pypi/pyversions/mahanai)](https://pypi.org/project/mahanai/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

</div>

MahanAI is a terminal coding agent that lets you switch freely between local/free models (Ollama, NVIDIA NIM) and paid providers (Claude, OpenAI Codex, any OpenAI-compatible endpoint) with opt-in automatic cost-saving routing. It ships with a unified local OpenAI/Anthropic gateway and side-by-side diff approval UI (`mahanai --server`), plus practical terminal touches like `/branch` and `/shell-history inject`.

---

## 60-Second Quickstart (Zero API Keys, Local Ollama)

No sign-ups, no OAuth prompts, and no paid API keys required.

```bash
# 1. Install Ollama (https://ollama.com/download) and pull a tool-capable coding model
ollama pull qwen2.5-coder:7b

# 2. Install MahanAI (lean core package) and launch
pip install mahanai
mahanai
```

On first launch, MahanAI automatically detects your local Ollama instance (`http://localhost:11434` or `$OLLAMA_HOST`), registers your installed models, selects a coding model as default, and drops you straight into the prompt. Re-run detection anytime with `mahanai --setup`.

<details>
<summary>Alternative: bootstrap with the included uv scripts (Linux, macOS, Windows)</summary>

Linux / macOS:

```bash
./scripts/get-started.sh
```

macOS Finder: double-click `scripts/get-started.command`.

Windows (PowerShell):

```powershell
# Standard safe setup — no -ExecutionPolicy Bypass needed.
# If your account has never enabled local scripts, run once:
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.\scripts\get-started.ps1
```

Or install directly on Windows without running any script:

```powershell
py -m pip install mahanai
mahanai
```

</details>

---

## Core Capabilities

- **Multi-provider model switching (`/models`)** — Switch mid-session across local Ollama, NVIDIA NIM, Claude (via Claude Code CLI), OpenAI Codex, or any OpenAI-compatible `/custom` endpoint.
- **File read/write/edit with inline diffs & approval prompts** — Every write/edit shows a colored diff and asks for confirmation before touching disk; shell commands require explicit approval.
- **Automatic cost-saving routing (`/route auto`)** — Opt-in routing delegates lightweight steps (code search, file summarization, read-only explanations, boilerplate) to a configured local/cheap model (e.g. Ollama or Claude Haiku) while keeping edits and refactors on your primary model. Run `/cost` to see how many calls were routed and your estimated savings.
- **Unified local gateway & approval UI (`mahanai --server`)** — Exposes your configured providers as one local OpenAI-compatible or Anthropic-compatible API on `127.0.0.1:8080`, paired with a minimal web UI for reviewing proposed file edits (side-by-side diffs) and shell commands.
- **Optional Docker shell sandbox (`--sandbox docker`)** — Runs shell commands inside a throw-away container mounted only to the current working directory (`--network none`, dropped capabilities, non-root user), with a clean error if Docker isn't installed.
- **Terminal workflow touches** — Save/switch session-only conversation branches with `/branch`, pull recent bash/zsh commands into context with `/shell-history inject`, outline before acting with `/plan on`, and track spend with `/cost`.

---

## Automatic Cost-Saving Routing

Keep a strong primary model selected for edits and refactors, and let a local Ollama model (or Claude Haiku) handle lightweight read-only steps:

```text
/route cheap qwen2.5-coder:7b   # or omit to auto-pick your first local Ollama model
/route auto                     # enable smart routing
/cost                           # view routed call count and estimated USD savings
/route off                      # send everything to the primary model again
```

Routing is conservative by default: any prompt mentioning edits, fixes, refactors, code blocks, or long context stays on the primary model.

---

## Local Gateway & Diff Approval UI

Start the gateway (binds to `127.0.0.1:8080` by default):

```bash
mahanai --server                          # OpenAI-compatible on 127.0.0.1:8080
mahanai --server --type anthropic         # Anthropic-compatible
mahanai --server --port 9000 --api-key sk-local
```

Connect your terminal agent so proposed file edits and shell commands appear in the browser for side-by-side diff review and one-click Approve/Deny:

```bash
mahanai --approval-url http://127.0.0.1:8080
```

Open `http://127.0.0.1:8080` and click **Review actions** in the sidebar. (You can also click **Load demo proposals** to preview the diff/shell approval UI without an active model.)

> To expose the gateway on your LAN, pass `--host 0.0.0.0` together with `--api-key`.

---

## Docker Sandbox Mode (Optional)

Run shell commands inside an isolated container mounted only to your current working directory:

```bash
mahanai --sandbox docker
```

Defaults: `python:3.12-slim`, `--network none`, `--cap-drop ALL`, `--security-opt no-new-privileges`, `--memory 1g`, `--pids-limit 256`. If Docker is not installed or the daemon isn't running, MahanAI exits cleanly with an actionable message instead of silently falling back to host execution.

Configure image, network, or memory via `MAHANAI_SANDBOX_IMAGE`, `MAHANAI_SANDBOX_NETWORK`, and `MAHANAI_SANDBOX_MEMORY`. See [SECURITY.md](SECURITY.md) for what the sandbox does and does not isolate.

---

## Providers & Configuration

| Provider | Setup |
|---|---|
| **Ollama (local, free)** | Auto-detected on first run, or `/add-ollama <name> localhost 11434` |
| **NVIDIA NIM** | `/api-key-nvidia <key>` or `MAHANAI_API_KEY=<key>` |
| **Claude (Opus, Sonnet, Haiku)** | Install [Claude Code](https://claude.ai/code) and sign in |
| **OpenAI Codex** | `/codex-login` (browser OAuth) |
| **Any OpenAI-compatible API** | `/custom http://your-server/v1 <model-name>` |

Credentials and settings are stored in `~/.config/mahanai/config.json` (mode `0600` on Linux/macOS) or `%APPDATA%\MahanAI\config.json` (Windows). Override the directory with `MAHANAI_CONFIG_DIR`.

### Key Commands

| Command | Description |
|---|---|
| `/models` | Interactive model picker |
| `/set-def-model` | Persist default model for future sessions |
| `/route auto\|off\|cheap <model>` | Opt-in cost-saving routing |
| `/cost` | Session token usage, cost, and routing savings |
| `/branch save\|load\|list\|clear` | Session-only conversation branching |
| `/shell-history inject` | Inject recent bash/zsh commands into context |
| `/plan on\|off` | Outline approach before responding |
| `/effort <low\|medium\|high\|very-high>` | Adjust reasoning depth |
| `/extras [enable\|disable <name>]` | Manage optional extras |
| `/init` | Generate a `MAHANAI.md` workspace context file |
| `/cmd [query]` | Search all slash commands |

---

## Optional Extras

The default `pip install mahanai` package installs only the lean core coding agent. High-privilege integrations and extra dependencies are **off by default** and are not imported unless you explicitly opt in.

| Extra | Install | Enable | What it adds |
|---|---|---|---|
| **Computer control (`/interact`)** | `pip install "mahanai[interact]"` | `/extras enable interact` then `/interact` | Screenshots, mouse, and keyboard control (Wayland helpers first, X11 `pyautogui` fallback). Disable anytime with `/interact remove`. |
| **Google Workspace OAuth** | `pip install "mahanai[google]"` | `/extras enable google` then `/google-ecosystem` | Local OAuth 2.0 PKCE (`google_credentials.json`, mode `0600`) unlocking 28 tools across Gmail, Calendar, Drive, Docs, Sheets, Slides, Tasks, Contacts, and YouTube. |
| **Plugin Store & `.mmd`/`.mai` plugins** | `pip install "mahanai[plugins]"` | `/extras enable plugins` | `/store` browse/install/upload, `/plugin-load`, `/plugin-audit`, custom `.mai` themes, and `.mmd` commands (`pytknwd(...)`, `python-intercept(...)`). See [SECURITY.md](SECURITY.md) before enabling. |
| **Clipboard images** | `pip install "mahanai[images]"` | Automatic once installed | Paste clipboard images into prompts (`/paste-image`, requires `Pillow`). |
| **Antigravity Gemini bridge** | `pip install "mahanai[bridge]"` | Select a Gemini model in `/models` | Local `127.0.0.1` FastAPI/uvicorn bridge for `agy` CLI models. |

You can also enable extras per session with an environment variable:

```bash
MAHANAI_EXTRAS=plugins,google mahanai
```

---

## Security & Releases

- Security threat model, sandbox boundaries, credential handling, and vulnerability reporting: [SECURITY.md](SECURITY.md)
- Release history and versioning policy: [CHANGELOG.md](CHANGELOG.md)

## License

MIT © The MahanAI Foundation
