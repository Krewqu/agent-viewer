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
| POST | `/auto` | Autonomous loop: scan → act → verify |
| POST | `/config` | Update config values |
| POST | `/mouse-safety` | Configure mouse safety settings |
| POST | `/vscode` | Proxy to VS Code bridge |

---

## Endpoint Details

### GET /status

Returns current server state.

**Response:**
```json
{
  "state": "idle",           // "idle" | "running" | "paused" | "waiting_approval" | "waiting_input"
  "region": "(left=0, top=0, width=1920, height=1080)",  // or null
  "provider": "anthropic",
  "step_count": 0,
  "auto_running": false,
  "auto_steps": [],
  "last_analysis": null,     // or { summary, proposed_actions, confidence, ... }
  "log": ["line1", "line2"]
}
```

### GET /screenshot

**Response:**
```json
{
  "image": "iVBORw0KGgo..."   // base64-encoded PNG
}
```
Returns `null` image if no region is set.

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
      "analysis": { "summary": "...", "proposed_actions": [...], "confidence": 0.85 },
      "error": null
    }
  ]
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
{ "region": "Region(left=0, top=0, width=1920, height=1080)" }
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
    "summary": "I see a VS Code window with main.py open...",
    "proposed_actions": [
      { "action": "click", "x": 500, "y": 300, "description": "Click on the file tab" }
    ],
    "confidence": 0.85,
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
  "target": "Power BI Desktop"    // optional hint
}
```

**Response:**
```json
{
  "result": "ok",
  "region": "Region(left=0, top=0, width=1720, height=1020)",
  "analysis": {
    "summary": "...",
    "proposed_actions": [...],
    "confidence": 0.82
  }
}
```

---

### POST /auto

Full autonomous loop. Scans, analyzes, executes actions, re-verifies — up to
`max_steps` iterations.

**Request:**
```json
{
  "target": "VS Code",            // optional: app to find
  "goal": "Open the terminal",    // optional: what to achieve
  "max_steps": 3,                 // default 3
  "sync": false                   // true = block until done; false = background
}
```

**Response (async, sync=false):**
```json
{
  "result": "started",
  "message": "Auto loop running in background. Poll /status for progress."
}
```

**Response (sync=true):**
```json
{
  "result": "ok",
  "steps": [
    {
      "step": 1,
      "summary": "I see VS Code with main.py open",
      "actions_taken": [],
      "skipped": "observe_first"
    },
    {
      "step": 2,
      "summary": "Clicking Terminal menu...",
      "actions_taken": [{ "action": "click", "x": 450, "y": 35 }],
      "confidence": 0.88
    }
  ],
  "region": "Region(...)"
}
```

**Behavior:**
- Step 1 is always observation-only (`observe_first=true`)
- Confidence below threshold (default 0.65) → actions skipped
- Max 1 action per step (then re-capture to verify)
- If no region is set, first step does a smart scan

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

**Request — Type text:**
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

| Action | Required params | Optional params |
|--------|----------------|-----------------|
| `click` | `x`, `y` | `button` ("left"/"right"/"middle"), `clicks` (int) |
| `double_click` | `x`, `y` | `button` |
| `right_click` | `x`, `y` | — |
| `type_text` | `text` | — |
| `press_key` | `key` | — |
| `hotkey` | `keys` (array) | — |
| `scroll` | `x`, `y`, `clicks` | — |
| `drag_to` | `start_x`, `start_y`, `end_x`, `end_y` | `duration` |
| `move_to` | `x`, `y` | — |

---

### POST /start

Start the agent loop (observe → analyze → propose → wait for approval).

**Request:**
```json
{
  "provider": "anthropic",       // optional, uses config default
  "mode": "step_by_step"         // "step_by_step" or "continuous"
}
```

### POST /stop

Stop the agent loop.

### POST /pause / /resume

Pause or resume the running agent.

### POST /approve

Approve proposed actions.

```json
{ "indices": [0, 1] }    // approve specific actions, or omit to approve all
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
  "enabled": true,         // master switch
  "conflict": "wait",      // "wait" | "abort" | "force"
  "guard_ms": 300,         // sampling window (ms)
  "restore": true,         // restore cursor position after action
  "max_wait": 8.0          // max seconds to wait for user idle
}
```

All fields are optional — send only what you want to change.

**Response:**
```json
{
  "result": "ok",
  "enabled": true,
  "conflict": "wait",
  "guard_ms": 300,
  "restore": true,
  "max_wait": 8.0
}
```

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
print(analysis["summary"])
print(analysis["proposed_actions"])
```

### Workflow 2: Smart Scan (find an app automatically)

```python
resp = requests.post(f"{BASE}/scan", json={"target": "Power BI Desktop"})
data = resp.json()
print(f"Found at: {data['region']}")
print(f"Analysis: {data['analysis']['summary']}")
```

### Workflow 3: Full Automation

```python
resp = requests.post(f"{BASE}/auto", json={
    "target": "Power BI Desktop",
    "goal": "Click Refresh to update the data",
    "max_steps": 5,
    "sync": True
})
for step in resp.json()["steps"]:
    print(f"Step {step['step']}: {step.get('summary', step.get('error', ''))}")
```

### Workflow 4: Direct Mouse/Keyboard Control

```python
# Click somewhere
requests.post(f"{BASE}/action", json={"action": "click", "x": 500, "y": 300})

# Type text
requests.post(f"{BASE}/action", json={"action": "type_text", "text": "Hello!"})

# Keyboard shortcut
requests.post(f"{BASE}/action", json={"action": "hotkey", "keys": ["ctrl", "s"]})
```

### Workflow 5: Observe → Decide → Act Loop (agent pattern)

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
print("After action:", resp.json()["analysis"]["summary"])
```

### Workflow 6: VS Code Integration

```python
# Get VS Code state
resp = requests.post(f"{BASE}/vscode", json={"action": "state"})
state = resp.json()
print(f"Active file: {state.get('activeEditor', {}).get('fileName')}")

# Open terminal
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

## Performance Characteristics

Measured on a typical Windows desktop (dual monitors, 3440×1440 + 1920×1200):

| Operation | Typical Time |
|-----------|-------------|
| Raw screenshot capture | ~66 ms |
| VS Code API call (state/command) | ~5-25 ms |
| Mouse click (safety ON) | ~700 ms |
| Mouse click (safety OFF) | ~270 ms |
| Key press | ~150 ms |
| Type 5 characters | ~340 ms |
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

1. **Always set a region first** (via `/scan`, `/region`, or `/region/full`) before calling `/capture`.
2. **Use `/scan`** to automatically find and focus an application — it handles multi-monitor setups.
3. **Coordinates from `/capture` and `/scan` are absolute screen coords** — pass them directly to `/action`.
4. **Use `/auto`** for simple goals — it handles the observe → act → verify loop for you.
5. **For complex workflows**, use the manual loop: `/capture` → inspect → `/action` → `/capture` → verify.
6. **Poll `/status`** to check `auto_running`, `state`, and `auto_steps` when using async `/auto`.
7. **Disable mouse safety** (`/mouse-safety` with `enabled: false`) for faster clicks when the user is not using the mouse.
8. **Use `/vscode`** to interact with VS Code programmatically (much faster than clicking UI elements).
9. **The AI analysis takes ~18 seconds** — if you just need to click a known location, use `/action` directly.
10. **Capture regions should be at least 200×200 pixels** for meaningful AI analysis.
