# Agent Viewer – Cursor Rules
#
# Drop this file at `.cursorrules` or `.cursor/rules` in any repo that
# uses Agent Viewer so the AI model can drive it.

## Agent Viewer (Desktop Automation API)

A REST-based desktop automation tool running on this machine.

### Server: http://127.0.0.1:23120

Start with: `python -m agent_viewer --port 23120`

### CRITICAL: Focus Before Typing

The #1 automation failure is typing into the wrong window.
ALWAYS call `/focus` before keyboard actions:

```
POST /focus        {"title": "Firefox"}
GET  /active_window                     ← verify
POST /action       {"action": "type_text", "text": "hello"}
```

### Endpoint Cheatsheet

```
GET  /status                            → health check
GET  /active_window                     → current focused window title
POST /focus       {title|pid|exe}       → focus a window
POST /scan        {target}              → find app, set capture region
POST /capture     {}                    → screenshot + AI analysis → coords
POST /action      {action, ...params}   → execute mouse/keyboard
POST /verified_click {x, y, ...}        → click and verify UI changed
POST /auto        {target, goal, ...}   → AI-driven multi-step automation
POST /region      {x, y, w, h}         → set capture region manually
POST /region/full {}                    → capture full screen
POST /vscode      {action, ...}        → VS Code API
```

### Actions (POST /action)

```
click           {x, y, button?}         → left/right/middle click
double_click    {x, y}
right_click     {x, y}
scroll          {x, y, clicks}          → positive=up, neg=down
type_text       {text}                  → clipboard-paste (fast, Unicode)
press_key       {key}                   → "enter", "tab", "escape", etc.
hotkey          {keys}                  → ["ctrl", "c"], ["alt", "f4"]
focus_window    {title?, pid?, exe?}    → bring window to front
wait            {seconds}
drag            {x1, y1, x2, y2}
move            {x, y}
```

### Key Facts

1. `/scan` → sets region. Call `/capture` after to get analysis.
2. Coordinates from `/capture` are absolute screen coords → pass directly to `/action`.
3. type_text uses clipboard paste — fast and supports all characters.
4. `/auto` defaults: max_steps=5, max_actions_per_step=3, confidence_threshold=0.40, observe_first=false.
5. `/verified_click` takes a screenshot after clicking and checks for UI change.
6. Mouse restore is OFF by default (prevents cursor jumps stealing focus).
7. AI analysis takes ~18s; direct actions take <1s. Skip analysis for known coords.
8. `POST /vscode {"action": "command", "command": "..."}` is faster than clicking VS Code UI.

### Workflow Template

```
POST /focus        {"title": "My App"}
GET  /active_window                      # verify focus
POST /scan         {"target": "My App"}
POST /capture      {}                    # AI reads the screen
# read proposed_actions from response
POST /action       {action_from_analysis}
POST /capture      {}                    # verify result
```

### Common Pitfalls

| Problem | Cause | Fix |
|---------|-------|-----|
| Typed into wrong app | Didn't focus first | `/focus` → `/active_window` → type |
| Click missed target | Small target on wide monitor | Use `/verified_click` or zoom in |
| Hotkey did nothing | Window wasn't active | `/focus` the right window first |
| `/auto` stopped early | Default max_steps too low | Set `max_steps: 8` or higher |
| Garbled text | Old char-by-char typing | type_text now uses clipboard (fixed) |

### Full Docs

- `AGENT_SETUP.md` → setup & config
- `AGENT_INSTRUCTIONS.md` → complete API reference
