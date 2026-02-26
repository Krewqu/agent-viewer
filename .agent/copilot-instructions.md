# Agent Viewer – Copilot Custom Instructions
#
# Place this file (or symlink it) at `.github/copilot-instructions.md` in any
# project that uses Agent Viewer, so Copilot knows how to drive it.

## Agent Viewer is available

This machine has **Agent Viewer** installed — a desktop automation tool with a REST API.
Use it to see the screen, click UI elements, type text, and interact with any desktop app.

### Server

- **Base URL**: `http://127.0.0.1:23120`
- **Python server**: start with `python -m agent_viewer --port 23120` from the Agent Viewer directory
- **VS Code bridge**: port `23119` (starts automatically with the extension)

### Key Endpoints

| What you want | Endpoint | Method |
|--------------|----------|--------|
| Check if server is up | `GET /status` | GET |
| See the screen | `POST /capture` | POST (needs region set first) |
| Find an app on screen | `POST /scan` with `{"target": "App Name"}` | POST |
| Click somewhere | `POST /action` with `{"action": "click", "x": N, "y": N}` | POST |
| Type text | `POST /action` with `{"action": "type_text", "text": "..."}` | POST |
| Press a key | `POST /action` with `{"action": "press_key", "key": "enter"}` | POST |
| Keyboard shortcut | `POST /action` with `{"action": "hotkey", "keys": ["ctrl", "s"]}` | POST |
| Automate a goal | `POST /auto` with `{"target": "App", "goal": "Do X", "max_steps": 5, "sync": true}` | POST |
| Use VS Code API | `POST /vscode` with `{"action": "state"}` or `{"action": "command", "command": "..."}` | POST |

### Workflow Pattern

```
1. POST /scan  {"target": "My App"}     → finds the app, sets region
2. POST /capture  {}                     → AI analyzes the screen
3. Read analysis.proposed_actions        → coordinates are absolute screen coords
4. POST /action  {first_proposed_action} → execute it
5. POST /capture  {}                     → verify the result
```

### Important Notes

- **Set a region before capturing**: use `/scan`, `/region`, or `/region/full`
- **Coordinates**: `/capture` and `/scan` return absolute screen coordinates — pass directly to `/action`
- **Speed**: AI analysis takes ~18s. Direct `/action` calls take <1s. For known locations, skip analysis.
- **VS Code API**: `POST /vscode {"action": "command", "command": "workbench.action.toggleTerminal"}` is much faster than clicking the Terminal menu
- **Mouse safety**: enabled by default. Disable for speed: `POST /mouse-safety {"enabled": false}`

### Full Documentation

See these files in the Agent Viewer directory:
- `AGENT_SETUP.md` — deployment and configuration
- `AGENT_INSTRUCTIONS.md` — complete API reference with examples
