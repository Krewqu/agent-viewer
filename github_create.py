"""Use Agent Viewer to create a GitHub repo via the browser.

This script drives Firefox through Agent Viewer's REST API:
1. Click Firefox address bar
2. Navigate to github.com/new
3. Fill in repo details
4. Create the repo
"""
import urllib.request
import json
import time
import sys

BASE = "http://127.0.0.1:23120"


def req(url, data=None, timeout=120):
    """HTTP helper."""
    if data is not None:
        body = json.dumps(data).encode()
        r = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    else:
        r = urllib.request.Request(url)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def action(name, **kwargs):
    """Execute an action through Agent Viewer."""
    payload = {"action": name, **kwargs}
    result = req(f"{BASE}/action", payload)
    print(f"  Action: {name} {kwargs} → {result.get('details', result.get('result'))}")
    time.sleep(0.3)
    return result


def capture_and_analyze(context=""):
    """Capture current region and get AI analysis."""
    # Use /scan with empty target to just capture+analyze current region
    status = req(f"{BASE}/status")
    if status.get("region") and "null" not in str(status.get("region")):
        # Region is set, use POST to /capture endpoint
        try:
            result = req(f"{BASE}/capture", {})
            analysis = result.get("analysis", {})
            summary = analysis.get("summary", analysis.get("observation", ""))
            print(f"\n  AI sees: {str(summary)[:300]}")
            return analysis
        except Exception as e:
            print(f"  Capture error: {e}, trying scan...")
    
    # Fallback to scan
    result = req(f"{BASE}/scan", {"target": context or "browser"})
    analysis = result.get("analysis", {})
    summary = analysis.get("summary", analysis.get("observation", ""))
    print(f"\n  AI sees: {str(summary)[:300]}")
    return analysis


def wait_for_page(seconds=3):
    """Wait for page to load."""
    print(f"  Waiting {seconds}s for page load...")
    time.sleep(seconds)


# ── Step 0: Find Firefox ──────────────────────────────────────────────
print("=" * 60)
print("  CREATING GITHUB REPO VIA BROWSER")
print("=" * 60)

print("\n[0] Finding Firefox...")
result = req(f"{BASE}/scan", {"target": "Firefox browser"})
region = result.get("region", "")
print(f"  Found browser, region: {region}")
analysis = result.get("analysis", {})
summary = str(analysis.get("summary", analysis.get("observation", "")))[:400]
print(f"  AI sees: {summary}")

# ── Step 1: Navigate to GitHub new repo page ──────────────────────────
print("\n[1] Navigating to github.com/new ...")

# Use Ctrl+L to focus the address bar (works in all browsers)
action("hotkey", keys=["ctrl", "l"])
time.sleep(0.5)

# Type the URL
action("type_text", text="https://github.com/new")
time.sleep(0.3)

# Press Enter
action("press_key", key="enter")
wait_for_page(5)

# ── Step 2: Analyze the GitHub new repo page ──────────────────────────
print("\n[2] Analyzing GitHub new repo page...")
analysis = capture_and_analyze("GitHub new repository page")
print(f"\n  Proposed actions: {json.dumps(analysis.get('proposed_actions', []), indent=2)[:400]}")

# ── Step 3: Fill in repository name ───────────────────────────────────
print("\n[3] Filling in repository details...")

# The AI analysis should show us the page. We need to find the repo name field.
# On github.com/new, the "Repository name" input is prominently displayed.
# Let's ask the AI specifically about form fields

print("  Looking for the repository name field...")
