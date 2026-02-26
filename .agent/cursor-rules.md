# Agent Viewer – Cursor Rules
#
# Place this file at `.cursor/rules` or `.cursorrules` in any project that uses
# Agent Viewer, so Cursor's AI knows how to drive it.

Agent Viewer is a desktop automation tool running on this machine. It captures
screenshots, sends them to AI for analysis, and executes mouse/keyboard actions.

## Quick Start

Server: http://127.0.0.1:23120
VS Code bridge: http://127.0.0.1:23119

Check if running: curl http://127.0.0.1:23120/status
Start server:     python -m agent_viewer --port 23120  (from Agent Viewer dir)

## API Cheatsheet

```
# Find an app on screen
POST /scan  {"target": "Power BI"}

# Capture + AI analysis (needs region set first — /scan sets it automatically)
POST /capture  {}
# Returns: { analysis: { summary, proposed_actions: [{action, x, y, ...}], confidence } }

# Execute action (coords are absolute screen pixels)
POST /action  {"action": "click", "x": 500, "y": 300}
POST /action  {"action": "type_text", "text": "hello"}
POST /action  {"action": "hotkey", "keys": ["ctrl", "s"]}
POST /action  {"action": "press_key", "key": "enter"}
POST /action  {"action": "scroll", "x": 500, "y": 300, "clicks": -3}

# Full auto (scan → analyze → act → verify, up to N steps)
POST /auto  {"target": "VS Code", "goal": "Open terminal", "max_steps": 5, "sync": true}

# VS Code commands (faster than clicking UI)
POST /vscode  {"action": "state"}
POST /vscode  {"action": "command", "command": "workbench.action.toggleTerminal"}

# Set region manually
POST /region  {"left": 0, "top": 0, "width": 1920, "height": 1080}

# Mouse safety control
POST /mouse-safety  {"enabled": false}
```

## Key Facts

- AI analysis takes ~18 seconds. Direct /action calls take <1 second.
- Coordinates from /capture and /scan are already absolute screen coords.
- Always set a region before /capture (use /scan to auto-detect).
- /auto does observe-first (step 1 = no clicks), then 1 action per step.
- Full docs: AGENT_SETUP.md and AGENT_INSTRUCTIONS.md in the Agent Viewer dir.
