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

### ⚠️ Golden Rule: Always Focus the Window First

The #1 cause of failed automations is typing or using hotkeys in the wrong window.
**Always call `/focus` before any keyboard interaction:**

```
POST /focus        {"title": "Firefox"}
GET  /active_window                          → verify it's focused
POST /action       {"action": "hotkey", "keys": ["ctrl", "l"]}
POST /action       {"action": "type_text", "text": "https://example.com"}
```

### Key Endpoints

| What you want | Endpoint | Method |
|--------------|----------|--------|
| Check if server is up | `GET /status` | GET |
| See which window is focused | `GET /active_window` | GET |
| Focus a specific window | `POST /focus` with `{"title": "App Name"}` | POST |
| See the screen | `POST /capture` | POST (needs region set first) |
| Find an app on screen | `POST /scan` with `{"target": "App Name"}` | POST |
| Click somewhere | `POST /action` with `{"action": "click", "x": N, "y": N}` | POST |
| Click + verify it worked | `POST /verified_click` with `{"x": N, "y": N}` | POST |
| Type text (clipboard paste) | `POST /action` with `{"action": "type_text", "text": "..."}` | POST |
| Press a key | `POST /action` with `{"action": "press_key", "key": "enter"}` | POST |
| Keyboard shortcut | `POST /action` with `{"action": "hotkey", "keys": ["ctrl", "s"]}` | POST |
| Automate a goal | `POST /auto` with `{"target": "App", "goal": "Do X", "max_steps": 5, "sync": true}` | POST |
| Use VS Code API | `POST /vscode` with `{"action": "state"}` or `{"action": "command", "command": "..."}` | POST |

### Recommended Workflow Pattern

```
1. POST /focus     {"title": "My App"}       → focus the window
2. GET  /active_window                        → verify focus
3. POST /scan      {"target": "My App"}       → finds the app, sets region
4. POST /capture   {}                         → AI analyzes the screen
5. Read analysis.proposed_actions             → coords are absolute screen coords
6. POST /action    {first_proposed_action}    → execute it
7. POST /capture   {}                         → verify the result
```

### Important Notes

- **Always focus first**: `POST /focus {"title": "..."}` before any keyboard action
- **Set a region before capturing**: use `/scan`, `/region`, or `/region/full`
- **Coordinates**: `/capture` and `/scan` return absolute screen coordinates — pass directly to `/action`
- **Verified clicks**: for critical buttons, use `/verified_click` to confirm the UI changed
- **type_text uses clipboard paste**: fast, Unicode-safe, works with any length
- **Speed**: AI analysis takes ~18s. Direct `/action` calls take <1s. For known locations, skip analysis.
- **VS Code API**: `POST /vscode {"action": "command", "command": "..."}` is much faster than clicking UI
- **Auto mode**: defaults to 5 steps, 3 actions/step, confidence threshold 0.40, observe_first=false
- **Mouse safety**: `restore` is OFF by default to prevent cursor-jump refocusing wrong window

### Full Documentation

See these files in the Agent Viewer directory:
- `AGENT_SETUP.md` — deployment and configuration
- `AGENT_INSTRUCTIONS.md` — complete API reference with examples and pitfalls
