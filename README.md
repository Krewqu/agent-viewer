# Agent Viewer

An AI-powered Windows desktop automation agent that captures screenshots, sends them to vision-capable AI models for analysis, and executes mouse/keyboard actions based on the AI's recommendations.

Built for autonomous troubleshooting workflows (e.g. Power BI Desktop, browser automation), but fully general-purpose with configurable system prompts.

## Features

- **Screen capture** – select any rectangular region or use full screen (multi-monitor aware)
- **Three AI providers**:
  - **Anthropic** – Claude with vision (requires API key)
  - **OpenAI-compatible** – OpenAI, Azure OpenAI, LM Studio, Ollama, or any compatible endpoint
  - **VS Code Copilot** – use your existing GitHub Copilot subscription via a companion extension
- **Mouse & keyboard control** – click, type (clipboard paste), scroll, hotkeys, drag – all via `pyautogui`
- **Window management** – focus windows by title/PID/exe, check active window title
- **Verified clicks** – click and confirm the UI actually changed (before/after pixel comparison)
- **Adaptive resolution** – automatically scales screenshot quality for ultrawide monitors
- **Two operating modes**:
  - **Step-by-step** – AI proposes actions, you approve/reject before execution
  - **Continuous** – AI acts autonomously (still respects a confidence threshold)
- **REST API** – headless HTTP server for programmatic control from any client
- **GUI** – Tkinter-based control panel with region selector, provider picker, live log, and approval workflow
- **VS Code sidebar panel** – full control from within VS Code via companion extension
- **Preset system prompts** – ships with a Power BI troubleshooting preset; add your own

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure

Copy the example config and add your API key:

```bash
copy config.example.yaml config.yaml
```

Edit `config.yaml` and choose your provider:

**Option A: Anthropic (requires API key)**
```yaml
provider: "anthropic"
api_key: "sk-ant-..."
model: "claude-sonnet-4-20250514"
```

**Option B: OpenAI / Azure / local models**
```yaml
provider: "openai"
openai_api_key: "sk-..."         # or set OPENAI_API_KEY env var
model: "gpt-4o"
openai_base_url: ""               # leave blank for OpenAI, or set for LM Studio/Ollama
```

**Option C: GitHub Copilot (no extra API key!)**
```yaml
provider: "vscode-lm"
```
Requires the companion VS Code extension – see [vscode-extension/README.md](vscode-extension/README.md).

### 3. Run

```bash
python -m agent_viewer --port 23120
```

Or with CLI options:

```bash
python -m agent_viewer --port 23120 --provider vscode-lm -v
```

Verify it's running:
```bash
curl http://127.0.0.1:23120/status
```

## Usage

### REST API (recommended for agents)

```python
import requests

BASE = "http://127.0.0.1:23120"

# Focus the target app
requests.post(f"{BASE}/focus", json={"title": "Firefox"})

# Set full-screen capture region
requests.post(f"{BASE}/region/full")

# Capture + AI analysis
resp = requests.post(f"{BASE}/capture")
analysis = resp.json()["analysis"]
print(analysis["observation"])

# Execute suggested action (coordinates are absolute screen coords)
if analysis["proposed_actions"]:
    requests.post(f"{BASE}/action", json=analysis["proposed_actions"][0])
```

### Tkinter GUI

```bash
python run.py                    # or: python -m agent_viewer.main
python run.py --preset powerbi   # with a preset
```

1. **Select Region** – click "Select Region" to draw a rectangle on screen, or "Full Screen"
2. **Choose Mode** – `step_by_step` (default) or `continuous`
3. **Start** – click Start to begin the observe → analyze → act loop
4. **Review & Approve** – in step-by-step mode, approve or reject proposed actions
5. **Single Capture** – for a one-shot analysis without the agent loop

### VS Code Sidebar Panel

1. **Install the extension** from `vscode-extension/`
2. **Start the Python server**: `python -m agent_viewer --port 23120`
3. **Open the Agent Viewer panel** in the VS Code sidebar
4. Click **Connect** to link to the running server

## Architecture

```
agent_viewer/
├── __init__.py           # Package metadata
├── __main__.py           # python -m agent_viewer entry point
├── main.py               # CLI entry point & config loading (Tkinter GUI)
├── server.py             # HTTP control server (headless, REST API)
├── capture.py            # Screen capture (mss + Pillow) + adaptive downscaling
├── controls.py           # Mouse/keyboard/window automation (pyautogui + Win32)
├── analyzer.py           # AI analysis (Anthropic / OpenAI / VS Code LM)
├── orchestrator.py       # Agent loop (observe → analyze → confirm → act)
├── region_selector.py    # Transparent overlay for drawing a capture region
└── ui.py                 # Tkinter GUI

vscode-extension/
├── extension.js          # Copilot bridge server + sidebar webview panel
└── package.json          # Extension manifest
```

### Key Endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /status` | Server state, region, provider |
| `GET /active_window` | Currently focused window title |
| `POST /focus` | Bring window to foreground by title/exe/PID |
| `POST /capture` | Capture region + AI analysis |
| `POST /scan` | Smart 2-pass: find app on screen → analyze |
| `POST /action` | Execute mouse/keyboard action |
| `POST /verified_click` | Click + verify UI changed |
| `POST /auto` | Full autonomous loop (scan → act → verify) |

See [AGENT_INSTRUCTIONS.md](AGENT_INSTRUCTIONS.md) for the complete API reference.

## Safety

- **Window focus verification**: `GET /active_window` and `POST /focus` prevent actions going to wrong windows
- **Verified clicks**: `POST /verified_click` captures before/after screenshots to confirm UI changed
- **Fail-safe**: moving the mouse to any screen corner triggers `pyautogui.FailSafeException`
- **Confidence threshold**: low-confidence actions are skipped or require user approval
- **Mouse safety**: detects when the human user is using the mouse, waits or aborts
- **Step-by-step mode**: every action requires explicit approval
- **Mouse restore OFF by default**: prevents cursor-jump-back from refocusing wrong windows

## AI Providers

| Provider | Config key | Requires | Vision support |
|----------|-----------|----------|----------------|
| `anthropic` | `api_key` | Anthropic API key | Full |
| `openai` | `openai_api_key` | OpenAI/Azure key or local server | Full (GPT-4o, etc.) |
| `vscode-lm` | — | VS Code + GitHub Copilot + extension | Full (via bridge) |

## Presets

Place `.txt` files in the `presets/` folder:

```bash
python run.py --preset powerbi
```

Included presets:
- **powerbi** – Power BI Desktop troubleshooting agent

## Using Agent Viewer in Other Projects

Agent Viewer is a standalone tool. To use it from another project:

1. **Install** on the target machine (clone + `pip install -r requirements.txt`)
2. **Start the server**: `python -m agent_viewer --port 23120`
3. **Call the REST API** from your project at `http://127.0.0.1:23120`

### For AI Agents

| File | Purpose |
|------|---------|
| [`AGENT_SETUP.md`](AGENT_SETUP.md) | Deployment guide — how to install, configure, and start |
| [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md) | Complete API reference with examples and workflows |
| [`agent_viewer_client.py`](agent_viewer_client.py) | Python client library — copy into any project |

### Python Client

Copy `agent_viewer_client.py` into your project:

```python
from agent_viewer_client import AgentViewer

av = AgentViewer()                     # connects to http://127.0.0.1:23120

# Always focus before typing!
av.focus_window("Firefox")
av.active_window()                     # verify: returns {"title": "..."}

av.scan("Power BI Desktop")           # find app on screen, set region
result = av.capture()                  # AI analysis
print(result["observation"])           # what the AI sees

av.click(500, 300)                     # click at screen coordinates
av.verified_click(800, 600)            # click + check UI changed
av.type_text("Hello!")                 # clipboard paste (fast, Unicode-safe)
av.hotkey("ctrl", "s")                # keyboard shortcut
```

## CLI Options

| Flag | Description |
|------|-------------|
| `-c`, `--config` | Path to config YAML (default: `config.yaml`) |
| `-k`, `--api-key` | API key (Anthropic or OpenAI, depending on provider) |
| `-m`, `--model` | Model name (default: `claude-sonnet-4-20250514`) |
| `-p`, `--preset` | System prompt preset name or file path |
| `--provider` | AI provider: `anthropic`, `openai`, or `vscode-lm` |
| `--port` | Server port (default: `23120`) |
| `--base-url` | Base URL for OpenAI-compatible API |
| `-v`, `--verbose` | Enable debug logging |

## Requirements

- **Python 3.10+** (3.11 or 3.12 recommended)
- **Windows** (uses `mss` for capture, `pyautogui` + Win32 API for input/window management)
- At least one AI provider configured

## License

MIT
