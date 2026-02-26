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

### What's New

- **Window focus management** — `POST /focus` and `GET /active_window` prevent the #1 automation failure: typing in the wrong window
- **Verified clicks** — `POST /verified_click` captures before/after screenshots to confirm a click hit its target
- **Clipboard-based typing** — `type_text` now pastes via clipboard (fast, Unicode-safe, reliable)
- **Adaptive image resolution** — ultrawide monitors (≥3440px) get 2560×1080 images so small buttons stay clickable
- **Better auto mode** — defaults: 5 steps, 3 actions/step, `observe_first=false`, confidence threshold 0.40
- **Mouse restore OFF** — no more cursor-jump-back refocusing the wrong window

---

## Prerequisites

| Requirement          | Minimum   | Notes |
|----------------------|-----------|-------|
| Python               | 3.10+     | 3.11 or 3.12 recommended |
| OS                   | Windows   | Uses `mss` + `pyautogui` + Win32 API (Linux/macOS possible but untested) |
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
git clone https://github.com/Krewqu/agent-viewer.git C:\Agent-viewer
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

## First Automation (Quick Test)

After the server is running, test with this Python snippet:

```python
import requests, time

BASE = "http://127.0.0.1:23120"

# 1. Check server is up
print(requests.get(f"{BASE}/status").json()["state"])  # "idle"

# 2. Check which window is focused
print(requests.get(f"{BASE}/active_window").json()["title"])

# 3. Focus a specific window (ALWAYS do this before typing!)
requests.post(f"{BASE}/focus", json={"title": "Notepad"})
time.sleep(0.3)

# 4. Type something
requests.post(f"{BASE}/action", json={"action": "type_text", "text": "Hello from Agent Viewer!"})

# 5. Full-screen capture + AI analysis
requests.post(f"{BASE}/region/full")
result = requests.post(f"{BASE}/capture").json()
print(result["analysis"]["observation"])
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
git submodule add https://github.com/Krewqu/agent-viewer.git tools/agent-viewer
pip install -r tools/agent-viewer/requirements.txt
python -m tools.agent-viewer.agent_viewer --port 23120
```

### Copy the client library

Drop `agent_viewer_client.py` into your project for a clean Python interface:

```python
from agent_viewer_client import AgentViewer

av = AgentViewer()
av.focus_window("Firefox")             # focus browser first!
av.hotkey("ctrl", "l")                 # address bar
av.type_text("https://example.com")    # clipboard paste
av.press_key("enter")
```

---

## Key Configuration

### config.yaml

```yaml
provider: "vscode-lm"                  # anthropic | openai | vscode-lm
confidence_threshold: 0.70             # agent loop: below this → ask user
auto_confidence_threshold: 0.40        # /auto endpoint: below this → skip action
mode: "step_by_step"                   # step_by_step | continuous
loop_interval: 2.0                     # seconds between agent ticks
max_steps: 100                         # safety limit
auto_settle_secs: 2.0                  # wait between /auto steps for UI to settle
```

### Environment Variables

| Variable | Purpose |
|----------|---------|
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `OPENAI_API_KEY` | OpenAI API key |
| `AGENT_VIEWER_TOKEN` | Optional auth token for the REST API |

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `Address already in use` on port 23120 | `Get-NetTCPConnection -LocalPort 23120 \| ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }` |
| `No module named 'agent_viewer'` | Run from project root: `cd C:\Agent-viewer` |
| Typing goes to wrong window | Use `POST /focus {"title": "..."}` before keyboard actions |
| Click misses the button | Use `POST /verified_click` or narrow capture region |
| VS Code bridge not responding | Reload VS Code: `Ctrl+Shift+P` → "Reload Window" |
| Copilot model not available | Ensure GitHub Copilot extension is active and signed in |
| `pyautogui.FailSafeException` | Mouse hit screen corner — safety feature, just retry |
| Auto mode skips all actions | Lower `confidence_threshold` or use manual capture → action loop |
| `__pycache__` import errors after code changes | `Remove-Item -Recurse -Force agent_viewer\__pycache__` then restart |

---

## Full Documentation

| Document | Contents |
|----------|----------|
| [README.md](README.md) | Overview, features, quick start |
| [AGENT_INSTRUCTIONS.md](AGENT_INSTRUCTIONS.md) | **Complete API reference** — every endpoint, payload, workflow, and pitfall |
| [agent_viewer_client.py](agent_viewer_client.py) | Drop-in Python client library |
| [config.example.yaml](config.example.yaml) | All configuration options with comments |
| [vscode-extension/README.md](vscode-extension/README.md) | VS Code extension setup |
