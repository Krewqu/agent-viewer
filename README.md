# Agent Viewer

A Windows desktop agent that captures screenshots of a defined screen region, sends them to **Anthropic Claude** (vision) for analysis, and can execute mouse/keyboard actions based on the AI's recommendations.

Built for autonomous troubleshooting workflows (e.g. Power BI Desktop), but fully general-purpose with configurable system prompts.

## Features

- **Screen capture** – select any rectangular region or use full screen
- **Three AI providers**:
  - **Anthropic** – Claude with vision (requires API key)
  - **OpenAI-compatible** – OpenAI, Azure OpenAI, LM Studio, Ollama, or any compatible endpoint
  - **VS Code Copilot** – use your existing GitHub Copilot subscription via a companion extension
- **Mouse & keyboard control** – click, type, scroll, hotkeys, drag – all via `pyautogui`
- **Two operating modes**:
  - **Step-by-step** – AI proposes actions, you approve/reject before execution
  - **Continuous** – AI acts autonomously (still respects a confidence threshold)
- **GUI** – Tkinter-based control panel with region selector, provider picker, live log, and approval workflow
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
python run.py
```

Or with CLI options:

```bash
python run.py --api-key sk-ant-... --preset powerbi --verbose
```

## Usage

1. **Select Region** – click "Select Region" to draw a rectangle on screen, or "Full Screen" for the entire display
2. **Choose Mode** – `step_by_step` (default) or `continuous`
3. **Start** – click ▶ Start to begin the observe → analyze → act loop
4. **Review & Approve** – in step-by-step mode, the AI shows its analysis and proposed actions; click ✓ Approve or ✗ Reject
5. **Answer questions** – if the AI needs clarification, type your answer and click Send
6. **Single Capture** – use 📷 Single Capture for a one-shot analysis without the agent loop

## Architecture

```
agent_viewer/
├── __init__.py           # Package metadata
├── __main__.py           # python -m agent_viewer entry point
├── main.py               # CLI entry point & config loading (Tkinter GUI)
├── server.py             # HTTP control server (headless, for VS Code panel)
├── capture.py            # Screen capture (mss + Pillow)
├── controls.py           # Mouse/keyboard automation (pyautogui)
├── analyzer.py           # AI analysis (Anthropic / OpenAI / VS Code LM)
├── orchestrator.py       # Agent loop (observe → analyze → confirm → act)
├── region_selector.py    # Transparent overlay for drawing a capture region
└── ui.py                 # Tkinter GUI

vscode-extension/
├── extension.js          # Copilot bridge server + sidebar webview panel
└── package.json          # Extension manifest
```

## Running

### Option 1: Standalone Tkinter GUI

```bash
python run.py                    # or: python -m agent_viewer.main
python run.py --preset powerbi   # with a preset
```

### Option 2: VS Code Sidebar Panel (recommended)

1. **Install the extension**: open `vscode-extension/` in VS Code and press **F5** (or `vsce package` → install `.vsix`)
2. **Start the Python control server** in a terminal:
   ```bash
   python -m agent_viewer           # listens on port 23120
   python -m agent_viewer --port 23120 --provider anthropic
   ```
   Or click **Launch Server** in the VS Code sidebar.
3. **Open the Agent Viewer panel** in the sidebar (eye icon in the Activity Bar)
4. Click **Connect** to link the panel to the running Python server
5. Use the panel to select a region, pick a provider, and start/stop the agent

## Presets

Place `.txt` files in the `presets/` folder. Each file contains a system prompt.
Use them with `--preset <name>` (without `.txt`):

```bash
python run.py --preset powerbi
```

Included presets:
- **powerbi** – Power BI Desktop troubleshooting agent

## AI Providers

| Provider | Config key | Requires | Vision support |
|----------|-----------|----------|----------------|
| `anthropic` | `api_key` | Anthropic API key | Full |
| `openai` | `openai_api_key` | OpenAI/Azure key or local server | Full (GPT-4o, etc.) |
| `vscode-lm` | — | VS Code + Copilot + companion extension | Limited* |

\* The VS Code LM API doesn’t yet support direct image input. The bridge passes screenshot context as text. For best results with vision, use `anthropic` or `openai`.

## VS Code Copilot Bridge

To use your Copilot subscription as the AI backend:

1. Open `vscode-extension/` in VS Code
2. Press **F5** to run (or package with `vsce package` and install the `.vsix`)
3. The bridge starts automatically on port `23119`
4. In Agent Viewer, select **vscode-lm** as the provider

## VS Code Sidebar Panel

The extension also provides a **sidebar webview panel** for controlling the agent directly from VS Code:

- **Connect** to the Python control server (port 23120)
- **Select Region** launches the transparent overlay, or enter coordinates manually
- **Provider picker** – choose Anthropic, OpenAI, or VS Code Copilot
- **Start / Pause / Stop** the agent loop
- **Approve / Reject** proposed actions
- **Single Capture** for one-shot analysis
- **Live preview** of the captured screenshot
- **Log** output streams in real time

## Safety

- **Fail-safe**: moving the mouse to any screen corner triggers `pyautogui.FailSafeException` and stops execution
- **Confidence threshold**: actions below 70% confidence always require user approval
- **Step-by-step mode**: every action requires explicit approval
- **No file overwrites**: the agent never saves over original files

## CLI Options

| Flag | Description |
|------|-------------|
| `-c`, `--config` | Path to config YAML (default: `config.yaml`) |
| `-k`, `--api-key` | API key (Anthropic or OpenAI, depending on provider) |
| `-m`, `--model` | Model name (default: `claude-sonnet-4-20250514`) |
| `-p`, `--preset` | System prompt preset name or file path |
| `--provider` | AI provider: `anthropic`, `openai`, or `vscode-lm` |
| `--base-url` | Base URL for OpenAI-compatible API |
| `-v`, `--verbose` | Enable debug logging |

## Requirements

- **Python 3.10+**
- **Windows** (uses `mss` for capture, `pyautogui` for input – works on other OS too but tested on Windows)
- **Anthropic API key** with access to a vision-capable model

## Using Agent Viewer in Other Projects

Agent Viewer is a standalone tool. To use it from another project or machine:

1. **Install** Agent Viewer on the target machine (clone + `pip install -r requirements.txt`)
2. **Start the server**: `python -m agent_viewer --port 23120`
3. **Call the REST API** from your project at `http://127.0.0.1:23120`

### For AI Agents

These files help AI agents understand and use the tool:

| File | Purpose |
|------|---------|
| [`AGENT_SETUP.md`](AGENT_SETUP.md) | Deployment guide — how to install, configure, and start |
| [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md) | Complete API reference with examples and workflows |
| [`.agent/copilot-instructions.md`](.agent/copilot-instructions.md) | Drop into `.github/copilot-instructions.md` for Copilot context |
| [`.agent/cursor-rules.md`](.agent/cursor-rules.md) | Drop into `.cursorrules` for Cursor context |
| [`agent_viewer_client.py`](agent_viewer_client.py) | Python client library — copy into any project |

### Python Client

Copy `agent_viewer_client.py` into your project:

```python
from agent_viewer_client import AgentViewer

av = AgentViewer()                     # connects to http://127.0.0.1:23120
av.scan("Power BI Desktop")           # find app on screen, set region
result = av.capture()                  # AI analysis
print(result["summary"])               # what the AI sees
av.click(500, 300)                     # click at screen coordinates
av.hotkey("ctrl", "s")                # keyboard shortcut
```

## License

MIT
