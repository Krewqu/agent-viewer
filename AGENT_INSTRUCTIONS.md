# Agent Viewer – API Reference for AI Agents

> **Audience**: AI coding agents that want to programmatically control Agent Viewer.
> This file describes every API endpoint, expected payloads, and common workflows.
>
> **Base URL**: `http://127.0.0.1:23120` (configurable via `--port`)

---

## Authentication

If `AGENT_VIEWER_TOKEN` is set (env var or `auth_token` in config), include:
```
Authorization: Bearer <token>
```

If no token is configured, auth is disabled (localhost-only access).

---

## Quick Reference

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/status` | Server state, region, provider, step count |
| GET | `/screenshot` | Current region screenshot as base64 PNG |
| GET | `/providers` | Available AI providers |
| GET | `/history` | Recent step records |
| GET | `/active_window` | Title of the currently focused window |
| POST | `/region` | Set capture region |
| POST | `/region/full` | Set region to full screen |
| POST | `/region/select` | Launch interactive mouse-drag selector |
| POST | `/region/clear` | Clear the current region |
| POST | `/start` | Start the agent loop |
| POST | `/stop` | Stop the agent |
| POST | `/pause` | Pause the agent |
| POST | `/resume` | Resume the agent |
| POST | `/approve` | Approve proposed actions |
| POST | `/reject` | Reject proposed actions |
| POST | `/input` | Send user input text |
| POST | `/capture` | Single capture + AI analysis |
| POST | `/scan` | Smart scan: find app → analyze |
| POST | `/action` | Execute a mouse/keyboard action directly |
| POST | `/focus` | Bring a window to the foreground |
| POST | `/verified_click` | Click and verify the UI changed |
| POST | `/auto` | Autonomous loop: scan → act → verify |
| POST | `/config` | Update config values |
| POST | `/mouse-safety` | Configure mouse safety settings |
| POST | `/vscode` | Proxy to VS Code bridge |

---

## ⚠️ Critical Lessons (Read First!)

These are hard-won patterns from real-world automation. Ignoring them is the #1
cause of failed workflows.

### 1. Always Verify Window Focus Before Typing

The most common failure mode: you press `Ctrl+L` or type a URL, but
it goes to VS Code instead of Firefox because the wrong window is focused.

**Always do this before any keyboard action:**
```python
# Check which window is focused
requests.get(f"{BASE}/active_window")

# Focus the correct window first
requests.post(f"{BASE}/focus", json={"title": "Firefox"})
# THEN type or use hotkeys
requests.post(f"{BASE}/action", json={"action": "hotkey", "keys": ["ctrl", "l"]})
requests.post(f"{BASE}/action", json={"action": "type_text", "text": "https://github.com"})
```

### 2. type_text Uses Clipboard Paste (Reliable)

`type_text` now pastes via the clipboard (`Ctrl+V`) instead of typing character-by-character.
This is:
- **Fast**: entire string arrives in one event
- **Unicode-safe**: works with any characters
- **Focus-safe**: less likely to drop characters if focus shifts

### 3. Use `/verified_click` for Important Buttons

When clicking a critical button (like "Create repository"), use `/verified_click`
instead of `/action`. It captures before/after screenshots and tells you whether
the UI actually changed.

### 4. Coordinates from `/capture` Are Already Screen Coords

The AI returns coordinates in image-pixel space, but the server converts them
to absolute screen coordinates before returning them. **Pass them directly to `/action`.**

### 5. Wide Monitors Get Higher Resolution Images

On ultrawide monitors (≥3440px), the server automatically sends higher resolution
images (2560×1080) to the AI so small buttons remain clickable. No config needed.

---

## Endpoint Details

### GET /status

Returns current server state.

**Response:**
```json
{
  "state": "idle",
  "region": "Region(x=0, y=0, w=1920, h=1080)",
  "provider": "anthropic",
  "mode": "step_by_step",
  "step": 0,
  "running": false,
  "log": ["[12:00:01] Server started"],
  "last_analysis": null,
  "auto_steps": [],
  "mouse_safety": {"enabled": true, "conflict": "wait", "guard_ms": 300, "restore": false, "max_wait": 8.0}
}
```

### GET /screenshot

**Response:**
```json
{
  "image": "iVBORw0KGgo..."
}
```
Returns empty string if no region is set.

### GET /providers

**Response:**
```json
{
  "available": ["anthropic", "openai", "vscode-lm"],
  "current": "anthropic"
}
```

### GET /history

**Response:**
```json
{
  "history": [
    {
      "step": 1,
      "analysis": { "observation": "...", "proposed_actions": [...], "confidence": 0.85 },
      "error": null
    }
  ]
}
```

### GET /active_window

Returns the title of the currently focused window. **Use this to verify focus
before typing or using hotkeys.**

**Response:**
```json
{
  "title": "Mozilla Firefox"
}
```

---

### POST /region

Set a specific capture region.

**Request:**
```json
{
  "left": 0,
  "top": 0,
  "width": 1920,
  "height": 1080
}
```

**Response:**
```json
{ "region": "Region(x=0, y=0, w=1920, h=1080)" }
```

### POST /region/full

Set region to full virtual screen (all monitors).

**Request:** `{}` (empty body or no body)

### POST /region/select

Launch transparent overlay for the user to draw a rectangle. Returns immediately;
selector runs in background.

**Request:** `{}`

### POST /region/clear

Remove the current region (sets it to `null`).

**Request:** `{}`

---

### POST /capture

Capture the current region and send to AI for analysis. **Requires a region to be set first.**

**Request:** `{}` (empty body)

**Response:**
```json
{
  "result": "ok",
  "analysis": {
    "observation": "I see a VS Code window with main.py open...",
    "diagnosis": "No issues detected",
    "proposed_actions": [
      { "action": "click", "x": 500, "y": 300, "description": "Click on the file tab" }
    ],
    "confidence": 0.85,
    "needs_user_input": false,
    "user_question": "",
    "raw_text": "..."
  }
}
```

**Note:** Coordinates in `proposed_actions` are **absolute screen coordinates** (already
converted from image-pixel space by the server). You can pass them directly to `/action`.

---

### POST /scan

Smart two-pass scan: captures all monitors → asks AI to find the target app →
re-captures just that window → analyzes it. **Automatically sets the region.**

**Request:**
```json
{
  "target": "Power BI Desktop"
}
```

**Response:**
```json
{
  "result": "ok",
  "region": "Region(x=0, y=0, w=1720, h=1020)",
  "analysis": {
    "observation": "...",
    "proposed_actions": [...],
    "confidence": 0.82
  }
}
```

---

### POST /focus

Bring a window to the foreground by title substring, process ID, or executable name.
**Use this before any keyboard interactions to prevent typing in the wrong window.**

**Request (by title — most common):**
```json
{ "title": "Firefox" }
```

**Request (by executable):**
```json
{ "exe": "firefox.exe" }
```

**Request (by PID):**
```json
{ "pid": 12345 }
```

**Response:**
```json
{
  "result": "ok",
  "success": true,
  "details": "Focused: 'GitHub - Mozilla Firefox'"
}
```

---

### POST /verified_click

Click at screen coordinates and verify the UI actually changed. Captures a small
region around the click point before and after, then compares pixel differences.

**Request:**
```json
{
  "x": 500,
  "y": 300,
  "button": "left",
  "radius": 80,
  "settle": 0.5
}
```

Only `x` and `y` are required. `radius` (default 80) controls the capture area
around the click. `settle` (default 0.5s) is the wait time before the after-screenshot.

**Response:**
```json
{
  "result": "ok",
  "click_success": true,
  "click_details": "Clicked at (500, 300)",
  "ui_changed": true,
  "pixel_diff": 42.7
}
```

If `ui_changed` is `false`, the click probably missed its target — try slightly
different coordinates or scroll the element into view first.

---

### POST /auto

Full autonomous loop. Scans, analyzes, executes actions, re-verifies — up to
`max_steps` iterations.

**Request:**
```json
{
  "target": "VS Code",
  "goal": "Open the terminal",
  "max_steps": 5,
  "observe_first": false,
  "confidence_threshold": 0.40,
  "max_actions_per_step": 3,
  "sync": true
}
```

| Field | Default | Description |
|-------|---------|-------------|
| `target` | `""` | App name for smart scan (skip if region already set) |
| `goal` | `""` | What to achieve (for completion detection) |
| `max_steps` | `5` | Max iterations of observe → act |
| `observe_first` | `false` | When true, step 1 is observation-only (no clicks) |
| `confidence_threshold` | `0.40` | Actions below this confidence are skipped |
| `max_actions_per_step` | `3` | How many actions to execute before re-capturing |
| `sync` | `false` | `true` = block until done; `false` = run in background |

**Response (sync=true):**
```json
{
  "result": "ok",
  "steps": [
    {
      "step": 1,
      "observation": "I see VS Code with main.py open",
      "diagnosis": "Terminal is not visible",
      "confidence": 0.88,
      "actions_proposed": [{"action": "click", "x": 450, "y": 35}],
      "actions_executed": [{"action": "click", "details": "Clicked at (450, 35)", "success": true}]
    }
  ],
  "region": "Region(...)"
}
```

**Response (async, sync=false):**
```json
{
  "result": "started",
  "message": "Auto loop running in background. Poll /status for progress."
}
```

---

### POST /action

Execute a single mouse/keyboard action directly.

**Request — Click:**
```json
{ "action": "click", "x": 500, "y": 300 }
```

**Request — Right-click:**
```json
{ "action": "click", "x": 500, "y": 300, "button": "right" }
```

**Request — Double-click:**
```json
{ "action": "double_click", "x": 500, "y": 300 }
```

**Request — Type text (pastes via clipboard — fast, Unicode-safe):**
```json
{ "action": "type_text", "text": "Hello, world!" }
```

**Request — Press a key:**
```json
{ "action": "press_key", "key": "enter" }
```

**Request — Hotkey combo:**
```json
{ "action": "hotkey", "keys": ["ctrl", "s"] }
```

**Request — Scroll:**
```json
{ "action": "scroll", "x": 500, "y": 300, "clicks": -3 }
```
Positive = scroll up, negative = scroll down.

**Request — Drag:**
```json
{
  "action": "drag_to",
  "start_x": 100, "start_y": 200,
  "end_x": 400,   "end_y": 200,
  "duration": 0.5
}
```

**Request — Move mouse (no click):**
```json
{ "action": "move_to", "x": 500, "y": 300 }
```

**Request — Focus a window:**
```json
{ "action": "focus_window", "title": "Firefox" }
```

**Request — Wait:**
```json
{ "action": "wait", "seconds": 2.0 }
```

**Response:**
```json
{
  "result": "ok",
  "action": "click",
  "success": true,
  "details": "Clicked at (500, 300)"
}
```

### Available Actions

| Action | Required params | Optional params | Notes |
|--------|----------------|-----------------|-------|
| `click` | `x`, `y` | `button` ("left"/"right"/"middle"), `clicks` (int) | |
| `double_click` | `x`, `y` | `button` | |
| `right_click` | `x`, `y` | — | |
| `type_text` | `text` | — | Uses clipboard paste (fast, Unicode-safe) |
| `type_unicode` | `text` | — | Alias for type_text |
| `press_key` | `key` | — | "enter", "tab", "escape", "f5", etc. |
| `hotkey` | `keys` (array) | — | e.g. ["ctrl", "s"], ["alt", "f4"] |
| `scroll` | `x`, `y`, `clicks` | — | positive=up, negative=down |
| `drag_to` | `start_x`, `start_y`, `end_x`, `end_y` | `duration` | |
| `move_to` | `x`, `y` | — | |
| `focus_window` | — | `title`, `pid`, `exe` | **Always use before typing!** |
| `select_all_copy` | — | — | Ctrl+A, Ctrl+C |
| `paste` | — | — | Ctrl+V |
| `undo` | — | — | Ctrl+Z |
| `wait` | — | `seconds` (default 1.0) | |

---

### POST /start

Start the agent loop (observe → analyze → propose → wait for approval).

**Request:**
```json
{
  "provider": "anthropic",
  "mode": "step_by_step"
}
```

### POST /stop

Stop the agent loop.

### POST /pause / /resume

Pause or resume the running agent.

### POST /approve

Approve proposed actions.

```json
{ "indices": [0, 1] }
```

### POST /reject

```json
{ "reason": "That doesn't look right" }
```

### POST /input

Send text when the agent asks a question.

```json
{ "text": "Yes, proceed with the refresh" }
```

---

### POST /config

Update any config value at runtime.

```json
{
  "provider": "openai",
  "model": "gpt-4o",
  "confidence_threshold": 0.80
}
```

---

### POST /mouse-safety

Configure mouse safety behavior (prevents conflicts with the human user).

**Request:**
```json
{
  "enabled": true,
  "conflict": "wait",
  "guard_ms": 300,
  "restore": false,
  "max_wait": 8.0
}
```

All fields are optional — send only what you want to change.

| Field | Default | Description |
|-------|---------|-------------|
| `enabled` | `true` | Master switch for mouse safety |
| `conflict` | `"wait"` | What to do when user is moving mouse: "wait", "abort", or "force" |
| `guard_ms` | `300` | Sampling window before acting (ms) |
| `restore` | `false` | Restore cursor position after action (can cause focus loss — leave off) |
| `max_wait` | `8.0` | Max seconds to wait for user to stop moving mouse |

**Important:** `restore` defaults to `false` because restoring the cursor after a click
can refocus the wrong window, which was the cause of many failed automations.

---

### POST /vscode

Proxy to VS Code bridge (port 23119). Requires the companion extension.

**Get VS Code state:**
```json
{ "action": "state" }
```
→ Returns: active editor, file name, selection, open files, terminal, etc.

**Execute a VS Code command:**
```json
{ "action": "command", "command": "workbench.action.toggleTerminal" }
```

**Open / read a file:**
```json
{ "action": "file", "path": "C:\\path\\to\\file.py" }
```

**List available commands:**
```json
{ "action": "commands" }
```

---

## Common Workflows

### Workflow 1: One-Shot Analysis

Capture a region and get AI analysis without executing anything.

```python
import requests

BASE = "http://127.0.0.1:23120"

# Set region
requests.post(f"{BASE}/region", json={"left": 0, "top": 0, "width": 1920, "height": 1080})

# Capture + analyze
resp = requests.post(f"{BASE}/capture")
analysis = resp.json()["analysis"]
print(analysis["observation"])
print(analysis["proposed_actions"])
```

### Workflow 2: Smart Scan (find an app automatically)

```python
resp = requests.post(f"{BASE}/scan", json={"target": "Power BI Desktop"})
data = resp.json()
print(f"Found at: {data['region']}")
print(f"Analysis: {data['analysis']['observation']}")
```

### Workflow 3: Browser Automation (focus-aware)

This is the recommended pattern for interacting with a browser. Note
the **focus_window** calls before every keyboard action.

```python
import requests, time

BASE = "http://127.0.0.1:23120"

# 1. Focus the browser FIRST
requests.post(f"{BASE}/focus", json={"title": "Firefox"})

# 2. Verify it worked
title = requests.get(f"{BASE}/active_window").json()["title"]
assert "Firefox" in title or "Mozilla" in title

# 3. Now it's safe to use keyboard shortcuts
requests.post(f"{BASE}/action", json={"action": "hotkey", "keys": ["ctrl", "l"]})
time.sleep(0.3)

# 4. Type the URL (uses clipboard paste — fast and reliable)
requests.post(f"{BASE}/action", json={"action": "type_text", "text": "https://github.com"})
requests.post(f"{BASE}/action", json={"action": "press_key", "key": "enter"})
time.sleep(3)  # wait for page load

# 5. Capture to see what loaded
requests.post(f"{BASE}/region/full")
resp = requests.post(f"{BASE}/capture")
print(resp.json()["analysis"]["observation"])
```

### Workflow 4: Click and Verify

Use `/verified_click` for important button presses where you need
to know if the click actually hit the target.

```python
# Click "Create repository" button and check it worked
resp = requests.post(f"{BASE}/verified_click", json={"x": 800, "y": 600})
result = resp.json()
if result["ui_changed"]:
    print("Button clicked successfully — UI changed")
else:
    print("Click may have missed — try different coordinates")
```

### Workflow 5: Full Automation

```python
resp = requests.post(f"{BASE}/auto", json={
    "target": "Power BI Desktop",
    "goal": "Click Refresh to update the data",
    "max_steps": 5,
    "max_actions_per_step": 3,
    "sync": True
})
for step in resp.json()["steps"]:
    print(f"Step {step['step']}: {step.get('observation', step.get('error', ''))}")
    for act in step.get("actions_executed", []):
        print(f"  -> {act['action']}: {act['details']}")
```

### Workflow 6: Direct Mouse/Keyboard Control

```python
# Focus window first!
requests.post(f"{BASE}/focus", json={"title": "Notepad"})

# Click somewhere
requests.post(f"{BASE}/action", json={"action": "click", "x": 500, "y": 300})

# Type text (clipboard paste — works with any characters)
requests.post(f"{BASE}/action", json={"action": "type_text", "text": "Hello, world!"})

# Keyboard shortcut
requests.post(f"{BASE}/action", json={"action": "hotkey", "keys": ["ctrl", "s"]})
```

### Workflow 7: Observe → Decide → Act Loop (agent pattern)

```python
import requests, time

BASE = "http://127.0.0.1:23120"

# 1. Smart scan to find and focus the app
requests.post(f"{BASE}/scan", json={"target": "My Application"})

# 2. Capture + analyze
resp = requests.post(f"{BASE}/capture")
analysis = resp.json()["analysis"]

# 3. Inspect proposed actions
for action in analysis.get("proposed_actions", []):
    print(f"  {action['action']} at ({action.get('x')}, {action.get('y')})")

# 4. Execute the first proposed action
if analysis["proposed_actions"]:
    act = analysis["proposed_actions"][0]
    requests.post(f"{BASE}/action", json=act)

# 5. Wait, then re-capture to verify
time.sleep(1)
resp = requests.post(f"{BASE}/capture")
print("After action:", resp.json()["analysis"]["observation"])
```

### Workflow 8: VS Code Integration

```python
# Get VS Code state
resp = requests.post(f"{BASE}/vscode", json={"action": "state"})
state = resp.json()
print(f"Active file: {state.get('activeEditor', {}).get('fileName')}")

# Open terminal (much faster than clicking the Terminal menu)
requests.post(f"{BASE}/vscode", json={
    "action": "command",
    "command": "workbench.action.toggleTerminal"
})

# Open a file
requests.post(f"{BASE}/vscode", json={
    "action": "file",
    "path": "C:\\project\\src\\main.py"
})
```

---

## Common Pitfalls & How to Avoid Them

| Pitfall | What Happens | Fix |
|---------|-------------|-----|
| Not focusing window before typing | Text/hotkeys go to VS Code or another app | Always `POST /focus` before keyboard actions |
| Mouse restore enabled | Cursor jumps back after click, refocusing wrong window | `POST /mouse-safety {"restore": false}` (now default) |
| Clicking small buttons on ultrawide monitors | Click misses by 15+ pixels | Server now auto-scales to 2560x1080 for wide monitors |
| Using `/auto` with too few `max_steps` | Only 1-2 observation steps, no execution | Default is now 5 steps with `observe_first=false` |
| Clicking without verifying | Don't know if click hit the target | Use `POST /verified_click` for critical buttons |
| Typing long text with old `typewrite()` | Slow, drops characters, ASCII-only | `type_text` now uses clipboard paste (automatic) |
| Confidence gate too aggressive | Actions skipped even when AI is 60% sure | Default auto threshold lowered to 0.40 |
| Tabbing through forms | Tab goes to unexpected elements | Prefer clicking directly on form fields instead of tabbing |

---

## Performance Characteristics

Measured on a typical Windows desktop (dual monitors, 3440x1440 + 1920x1200):

| Operation | Typical Time |
|-----------|-------------|
| Raw screenshot capture | ~66 ms |
| VS Code API call (state/command) | ~5-25 ms |
| Mouse click (safety ON) | ~700 ms |
| Mouse click (safety OFF) | ~270 ms |
| Key press | ~150 ms |
| Type text (clipboard paste) | ~200 ms (any length) |
| Focus window | ~200 ms |
| Verified click | ~800 ms |
| Capture + AI analysis | ~18-19 sec |
| Smart scan (2-pass) | ~25-27 sec |
| Auto step (1 iteration) | ~18-19 sec |

**The AI round-trip dominates** (~99% of total time). Captures and clicks are fast.
For speed-critical automation, prefer `/action` (direct control) over `/capture` (AI analysis).

---

## Error Handling

All endpoints return JSON. Errors include an `"error"` key:

```json
{ "error": "No region set", "result": "error" }
```

HTTP status codes:
- `200` — success
- `400` — bad request (missing fields)
- `404` — unknown endpoint
- `500` — server error
- `502` — VS Code bridge unreachable

---

## Tips for AI Agents

1. **Always focus the window first** — `POST /focus {"title": "Firefox"}` before any keyboard action. This is the #1 cause of failed automations.
2. **Check focus** — `GET /active_window` to verify which window is in front before typing.
3. **Set a region** (via `/scan`, `/region`, or `/region/full`) before calling `/capture`.
4. **Use `/scan`** to automatically find and focus an application — it handles multi-monitor setups.
5. **Coordinates from `/capture` and `/scan` are absolute screen coords** — pass them directly to `/action`.
6. **Use `/verified_click`** for critical buttons — it tells you if the click actually changed something.
7. **Use `/auto`** for simple goals — it handles the observe → act → verify loop. Default: 5 steps, 3 actions per step, confidence threshold 0.40.
8. **For complex workflows**, use the manual loop: `/focus` → `/capture` → inspect → `/action` → `/capture` → verify.
9. **Poll `/status`** to check `auto_running`, `state`, and `auto_steps` when using async `/auto`.
10. **Disable mouse safety** (`/mouse-safety` with `enabled: false`) for faster clicks when the user is not actively using the mouse.
11. **Use `/vscode`** to interact with VS Code programmatically (much faster than clicking UI elements).
12. **The AI analysis takes ~18 seconds** — if you know exact coordinates, use `/action` directly.
13. **Capture regions should be at least 200x200 pixels** for meaningful AI analysis.
14. **Prefer clicking form fields directly** over using Tab to navigate — Tab is unreliable on web forms.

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
| `confidence_threshold` | float | `0.70` | Below this → always ask user (agent loop) |
| `auto_confidence_threshold` | float | `0.40` | Below this → skip actions in `/auto` |
| `loop_interval` | float | `2.0` | Seconds between ticks in continuous mode |
| `max_steps` | int | `100` | Safety limit for agent loop |
| `auto_settle_secs` | float | `2.0` | Wait time between auto steps for UI to settle |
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
| Typing goes to wrong window | Use `POST /focus {"title": "..."}` before any keyboard action |
| Click misses the button | Use `/verified_click` to confirm, or narrow the capture region |
| `Address already in use` | Kill existing process on the port (see AGENT_SETUP.md) |
| `No module named 'agent_viewer'` | Run from the project root: `cd C:\Agent-viewer` |
| VS Code bridge not responding | Reload VS Code window (`Ctrl+Shift+P` → "Reload Window") |
| Copilot model not available | Ensure GitHub Copilot extension is active and signed in |
| `pyautogui.FailSafeException` | Mouse hit screen corner. This is a safety feature. |
| Screenshots are black | Some apps (DRM-protected) block screen capture |
| Auto mode skips all actions | Confidence too low — lower `confidence_threshold` or use manual loop |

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
- **To always use `focus_window` before keyboard actions**

See `presets/powerbi.txt` for a full example.
