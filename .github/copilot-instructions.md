# Agent Viewer – Copilot Instructions

This workspace has **Agent Viewer** — a desktop automation tool that lets you see
the screen, click elements, type text, and control any desktop application.

## Available Tools

You have three tools for desktop automation:

### `agentViewer_see` — Look at the screen
- Call with `{ "target": "Firefox" }` to find and capture a specific app
- Call with `{}` to capture the current region / full screen
- Returns: description of what's visible + proposed actions with screen coordinates

### `agentViewer_act` — Perform an action
- `{ "action": "focus_window", "title": "Firefox" }` — focus a window (**always do this before typing**)
- `{ "action": "click", "x": 500, "y": 300 }` — click at coordinates from `agentViewer_see`
- `{ "action": "type_text", "text": "hello world" }` — type text (uses clipboard paste)
- `{ "action": "press_key", "key": "enter" }` — press a key
- `{ "action": "hotkey", "keys": ["ctrl", "s"] }` — keyboard shortcut
- `{ "action": "scroll", "x": 500, "y": 400, "clicks": -3 }` — scroll (negative=down)
- `{ "action": "read_text" }` — read ALL text from the focused window (Ctrl+A → Ctrl+C → returns text, no screenshot needed)
- `{ "action": "get_clipboard" }` — read current clipboard content
- `{ "action": "set_clipboard", "text": "data" }` — set clipboard content
- `{ "action": "next_tab" }` — switch to next tab (Ctrl+Tab, works in any tabbed app)
- `{ "action": "prev_tab" }` — switch to previous tab (Ctrl+Shift+Tab)
- `{ "action": "list_windows" }` — list all visible windows with title, PID, and exe name

### `agentViewer_auto` — Autonomous multi-step goal
- `{ "goal": "Create a new repo called my-project", "target": "Firefox", "max_steps": 8 }`
- Handles complex multi-step tasks end-to-end

## Critical Rules

1. **Always focus the window before typing or using hotkeys:**
   ```
   agentViewer_act({ action: "focus_window", title: "Firefox" })
   agentViewer_act({ action: "type_text", text: "hello" })
   ```

2. **Always verify after acting** — call `agentViewer_see` after clicks/typing to confirm it worked

3. **Coordinates come from `agentViewer_see`** — never guess coordinates, always look first

4. **The server auto-starts** — if it's not running, the tools will launch it automatically

5. **Use `read_text` instead of screenshots when you need text content** — it's instant, exact, and handles long documents. Only use `agentViewer_see` when you need to see the UI layout or find coordinates.

6. **Use `list_windows` to discover what's open** — before guessing window titles, list all windows first.

7. **Use `next_tab` / `prev_tab` to cycle through tabs** — works in browsers, editors, Notepad, and any tabbed app. Combine with `read_text` to read content from each tab.
