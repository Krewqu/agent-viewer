# Agent Viewer – Deployment & Setup Guide

> **Audience**: AI coding agents (Copilot, Cursor, Cline, etc.) and human developers
> setting up Agent Viewer on a new machine or in a new project.

---

## What Is Agent Viewer?

A Windows desktop automation tool that:
1. **Captures** a screen region (screenshot)
2. **Sends** it to an AI model (Anthropic Claude, OpenAI, or GitHub Copilot via VS Code)
3. **Receives** structured analysis with proposed mouse/keyboard actions
4. **Executes** those actions on the real desktop

It exposes a **REST API** (default port `23120`) so any client — a VS Code extension,
a script, or another agent — can drive it programmatically.

---

## Prerequisites

| Requirement          | Minimum   | Notes |
|----------------------|-----------|-------|
| Python               | 3.10+     | 3.11 or 3.12 recommended |
| OS                   | Windows   | Uses `mss` + `pyautogui` (Linux/macOS possible but untested) |
| AI Provider (pick 1) | See below | At least one is required |

### AI Provider Options

| Provider     | Config key       | Needs                          | Best for |
|-------------|------------------|--------------------------------|----------|
| `anthropic` | `api_key`        | Anthropic API key              | Best vision quality |
| `openai`    | `openai_api_key` | OpenAI / Azure / local LLM key | Flexibility, local models |
| `vscode-lm` | —               | VS Code + GitHub Copilot       | Zero-cost if you have Copilot |

---

## Quick Deploy (5 steps)

### 1. Clone or copy the project

```powershell
git clone <repo-url> C:\Agent-viewer
cd C:\Agent-viewer
```

### 2. Install Python dependencies

```powershell
pip install -r requirements.txt
```

Dependencies: `anthropic`, `openai`, `Pillow`, `mss`, `pyautogui`, `pyperclip`, `PyYAML`

### 3. Create config

```powershell
copy config.example.yaml config.yaml
```

Edit `config.yaml`:

```yaml
# Option A: Anthropic
provider: "anthropic"
api_key: "sk-ant-..."

# Option B: OpenAI / Azure / local
provider: "openai"
openai_api_key: "sk-..."
openai_base_url: ""        # Leave blank for OpenAI, or http://localhost:1234/v1 for LM Studio

# Option C: GitHub Copilot (no API key needed)
provider: "vscode-lm"
```

Or set environment variables instead:
```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
# or
$env:OPENAI_API_KEY = "sk-..."
```

### 4. Start the server

```powershell
python -m agent_viewer --port 23120
# With verbose logging:
python -m agent_viewer --port 23120 -v
# With specific provider:
python -m agent_viewer --port 23120 --provider vscode-lm
```

### 5. Verify it's running

```powershell
curl http://127.0.0.1:23120/status
```

Expected: `{"state": "idle", "region": null, ...}`

---

## VS Code Extension Setup (for `vscode-lm` provider)

The companion extension runs a bridge on port `23119` that lets Agent Viewer
use your existing GitHub Copilot subscription.

### Install via symlink (development)

```powershell
# Windows — create a junction link
cmd /c mklink /J "$env:USERPROFILE\.vscode\extensions\agent-viewer-bridge" "C:\Agent-viewer\vscode-extension"
```

### Install via VSIX (production)

```powershell
cd vscode-extension
npx vsce package
code --install-extension agent-viewer-bridge-*.vsix
```

After installing, **reload VS Code**. The bridge starts automatically on port `23119`.

Verify:
```powershell
curl http://127.0.0.1:23119/v1/vscode/state
```

---

## Deploying to a New Project

Agent Viewer is a standalone tool — it doesn't need to live inside your project.
To use it from another project:

1. Install Agent Viewer somewhere on the machine (e.g. `C:\Agent-viewer`)
2. Start the server: `python -m agent_viewer --port 23120`
3. From your project, call the REST API at `http://127.0.0.1:23120`

### Embedding as a submodule

```powershell
git submodule add <repo-url> tools/agent-viewer
pip install -r tools/agent-viewer/requirements.txt
python -m tools.agent-viewer.agent_viewer --port 23120
```

---

## Configuration Reference

All settings go in `config.yaml` (or pass via CLI / env vars).

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `provider` | string | `"anthropic"` | AI provider: `anthropic`, `openai`, `vscode-lm` |
| `api_key` | string | `""` | Anthropic API key (or `ANTHROPIC_API_KEY` env var) |
| `openai_api_key` | string | `""` | OpenAI API key (or `OPENAI_API_KEY` env var) |
| `openai_base_url` | string | `""` | OpenAI-compatible base URL |
| `model` | string | `"claude-sonnet-4-20250514"` | Model name |
| `mode` | string | `"step_by_step"` | Agent mode: `step_by_step` or `continuous` |
| `confidence_threshold` | float | `0.70` | Below this → always ask user |
| `loop_interval` | float | `2.0` | Seconds between ticks in continuous mode |
| `max_steps` | int | `100` | Safety limit for agent loop |
| `system_prompt` | string | `""` | Custom system prompt or preset name |
| `auth_token` | string | `""` | Optional API auth token (or `AGENT_VIEWER_TOKEN` env) |

### CLI Flags

| Flag | Description |
|------|-------------|
| `-c`, `--config` | Path to YAML config file |
| `-p`, `--port`   | Server port (default: `23120`) |
| `--provider`     | Override provider |
| `-v`, `--verbose` | Debug logging |

---

## Network Ports

| Port  | Service | Purpose |
|-------|---------|---------|
| 23120 | Python server | Main control API |
| 23119 | VS Code extension | Copilot bridge + VS Code commands |

Both bind to `127.0.0.1` only. No external access unless you configure otherwise.

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `Address already in use` | Kill existing process: `Get-NetTCPConnection -LocalPort 23120 \| Stop-Process` |
| `No module named 'agent_viewer'` | Run from the project root: `cd C:\Agent-viewer` |
| VS Code bridge not responding | Reload VS Code window (`Ctrl+Shift+P` → "Reload Window") |
| Copilot model not available | Ensure GitHub Copilot extension is active and signed in |
| `pyautogui.FailSafeException` | Mouse hit screen corner. This is a safety feature. |
| Screenshots are black | Some apps (DRM-protected) block screen capture |

---

## Custom System Prompts (Presets)

Place `.txt` files in the `presets/` folder:

```
presets/
  powerbi.txt      # Power BI troubleshooting agent
  your_app.txt     # Your custom prompt
```

Use with: `python -m agent_viewer --config config.yaml` and set `system_prompt: "your_app"` in config,
or `--preset your_app` on the CLI.

A preset should tell the AI:
- What application it's looking at
- What to observe and diagnose
- What actions are safe / unsafe
- What format to respond in

See `presets/powerbi.txt` for a full example.
