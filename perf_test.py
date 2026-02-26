"""Performance benchmark for Agent Viewer.

Tests raw speed of: capture, mouse move, key press, scan, analyze.
Uses ONLY non-destructive operations (move_to instead of click,
Escape/Shift instead of typing) so nothing on screen is affected.
Prints a summary table at the end.
"""
import time
import json
import urllib.request

BASE = "http://127.0.0.1:23120"
BRIDGE = "http://127.0.0.1:23119"


def req(url, data=None, method=None):
    """Quick HTTP helper; returns parsed JSON."""
    if data is not None:
        body = json.dumps(data).encode()
        r = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method=method or "POST")
    else:
        r = urllib.request.Request(url, method=method or "GET")
    with urllib.request.urlopen(r, timeout=60) as resp:
        return json.loads(resp.read().decode())


def timed(label, fn, *args, **kw):
    """Run fn, print & return elapsed ms."""
    t0 = time.perf_counter()
    result = fn(*args, **kw)
    ms = (time.perf_counter() - t0) * 1000
    print(f"  {label:.<50s} {ms:8.1f} ms")
    return ms, result


# ── Setup ──────────────────────────────────────────────────────────────
print("=" * 65)
print("  AGENT VIEWER PERFORMANCE BENCHMARK")
print("=" * 65)

status = req(f"{BASE}/status")
print(f"Server: {status['state']}  Provider: {status.get('provider')}")
print(f"Region: {status.get('region')}")
print()

results = {}

# ── 1. Raw capture speed (no AI) ──────────────────────────────────────
print("[1] RAW CAPTURE (screenshot only, no analysis)")
times = []
for i in range(5):
    ms, _ = timed(f"capture #{i+1}", req, f"{BASE}/screenshot")
    times.append(ms)
avg = sum(times) / len(times)
results["capture_avg_ms"] = avg
print(f"  >>> Average: {avg:.1f} ms\n")

# ── 2. Mouse move (with safety guard) ────────────────────────────────
# Uses move_to instead of click so we never interact with whatever is on screen.
print("[2] MOUSE MOVE (with safety guard)")
move_data = {"action": "move_to", "x": 960, "y": 540}
times = []
for i in range(5):
    ms, r = timed(f"move #{i+1}", req, f"{BASE}/action", move_data)
    times.append(ms)
avg = sum(times) / len(times)
results["move_avg_ms"] = avg
print(f"  >>> Average: {avg:.1f} ms\n")

# ── 3. Mouse move (safety OFF for raw speed) ─────────────────────────
print("[3] MOUSE MOVE (safety OFF)")
req(f"{BASE}/mouse-safety", {"enabled": False})
times = []
for i in range(5):
    ms, r = timed(f"move-fast #{i+1}", req, f"{BASE}/action", move_data)
    times.append(ms)
avg = sum(times) / len(times)
results["move_nosafety_avg_ms"] = avg
req(f"{BASE}/mouse-safety", {"enabled": True})  # restore
print(f"  >>> Average: {avg:.1f} ms\n")

# ── 4. Keyboard (safe key presses only — no typing into windows) ─────
# We only measure press_key with harmless keys that won't affect
# whatever app is currently focused.
print("[4] KEYBOARD (safe key presses only)")
ms_h, _ = timed("press_key Escape", req, f"{BASE}/action", {"action": "press_key", "key": "escape"})
results["keypress_ms"] = ms_h

ms_h2, _ = timed("press_key Shift", req, f"{BASE}/action", {"action": "press_key", "key": "shift"})
results["keypress2_ms"] = ms_h2
print()

# ── 5. VS Code bridge (programmatic, no mouse) ───────────────────────
print("[5] VS CODE BRIDGE (API, no mouse)")
ms_state, _ = timed("GET /v1/vscode/state", req, f"{BRIDGE}/v1/vscode/state")
results["vscode_state_ms"] = ms_state

ms_cmd, _ = timed("POST /v1/vscode/command (togglePanel)", req, f"{BRIDGE}/v1/vscode/command", {"command": "workbench.action.togglePanel"})
results["vscode_command_ms"] = ms_cmd
# toggle back
req(f"{BRIDGE}/v1/vscode/command", {"command": "workbench.action.togglePanel"})

ms_cmds, _ = timed("GET /v1/vscode/commands (list 500)", req, f"{BRIDGE}/v1/vscode/commands")
results["vscode_commands_list_ms"] = ms_cmds
print()

# ── 6. Single capture + AI analysis ──────────────────────────────────
print("[6] CAPTURE + AI ANALYSIS (single_capture via /capture)")
ms_cap, cap_result = timed("capture + analyze", req, f"{BASE}/capture", {})
results["capture_analyze_ms"] = ms_cap
obs = str(cap_result.get("analysis", {}).get("observation", ""))[:120]
if obs:
    print(f"  observation: {obs}...")
print()

# ── 7. Smart scan (full desktop → locate → recapture → analyze) ──────
print("[7] SMART SCAN (locate VS Code + analyze)")
# Clear region first so smart_scan runs
req(f"{BASE}/region/clear", {})
ms_scan, scan_result = timed("smart scan (2-pass)", req, f"{BASE}/scan", {"target": "Visual Studio Code"})
results["smart_scan_ms"] = ms_scan
print()

# ── 8. Full auto step (observe-only) ─────────────────────────────────
print("[8] FULL AUTO STEP (1 step, observe-only, sync)")
auto_data = {
    "target": "Visual Studio Code",
    "goal": "Describe what you see",
    "max_steps": 1,
    "observe_first": True,
    "sync": True,
}
ms_auto, auto_r = timed("auto (1 step sync)", req, f"{BASE}/auto", auto_data)
results["auto_1step_ms"] = ms_auto
print()

# ── Summary ──────────────────────────────────────────────────────────
print("=" * 65)
print("  SUMMARY")
print("=" * 65)
for k, v in sorted(results.items()):
    print(f"  {k:.<45s} {v:8.1f} ms")
print("=" * 65)

# Throughput estimates
cap_per_s = 1000.0 / results["capture_avg_ms"] if results["capture_avg_ms"] > 0 else 0
moves_per_s = 1000.0 / results["move_nosafety_avg_ms"] if results["move_nosafety_avg_ms"] > 0 else 0
print(f"\n  Captures/sec (raw):  {cap_per_s:.1f}")
print(f"  Moves/sec (no safety): {moves_per_s:.1f}")
print(f"  AI analysis overhead: {results['capture_analyze_ms'] - results['capture_avg_ms']:.0f} ms")
print(f"  Smart scan total:    {results['smart_scan_ms']:.0f} ms")
print(f"  Auto step total:     {results['auto_1step_ms']:.0f} ms")
