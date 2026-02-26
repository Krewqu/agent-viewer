// Agent Viewer – VS Code Extension
//
// 1. Copilot Bridge: HTTP server proxying to VS Code Language Model API
// 2. Control Panel:  Sidebar webview for controlling the Python agent

const vscode = require('vscode');
const http = require('http');

let server = null;
let outputChannel = null;
let controlServerProcess = null;
let _agentTerminal = null;

// Only allow connections from localhost / VS Code webview origins
function isLocalhostOrigin(origin) {
    if (!origin) return true; // same-origin (no header)
    return /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin)
        || origin.startsWith('vscode-webview://');
}

function corsOrigin(reqOrigin) {
    if (isLocalhostOrigin(reqOrigin) && reqOrigin) return reqOrigin;
    return 'http://127.0.0.1';
}

/**
 * @param {vscode.ExtensionContext} context
 */
function activate(context) {
    outputChannel = vscode.window.createOutputChannel('Agent Viewer');
    outputChannel.appendLine('Agent Viewer extension activated.');

    // Register the webview sidebar provider
    const provider = new AgentViewerPanelProvider(context.extensionUri);
    context.subscriptions.push(
        vscode.window.registerWebviewViewProvider('agentViewer.controlPanel', provider, {
            webviewOptions: { retainContextWhenHidden: true },
        }),
    );

    // Register commands
    context.subscriptions.push(
        vscode.commands.registerCommand('agentViewerBridge.start', () => startServer()),
        vscode.commands.registerCommand('agentViewerBridge.stop', () => stopServer()),
        vscode.commands.registerCommand('agentViewer.startServer', () => launchPythonServer()),
        vscode.commands.registerCommand('agentViewer.openPanel', () => {
            vscode.commands.executeCommand('agentViewer.controlPanel.focus');
        }),
    );

    // Auto-start bridge if configured
    const config = vscode.workspace.getConfiguration('agentViewerBridge');
    if (config.get('autoStart', true)) {
        startServer();
    }

    // Auto-start Python control server if configured
    const agentConfig = vscode.workspace.getConfiguration('agentViewer');
    if (agentConfig.get('autoStartServer', true)) {
        launchPythonServer();
    }
}

function deactivate() {
    stopServer();
    if (controlServerProcess) {
        controlServerProcess.kill();
        controlServerProcess = null;
    }
}

// ═══════════════════════════════════════════════════════════════════════
// Webview Sidebar Panel
// ═══════════════════════════════════════════════════════════════════════

class AgentViewerPanelProvider {
    constructor(extensionUri) {
        this._extensionUri = extensionUri;
        this._view = null;
    }

    resolveWebviewView(webviewView, _context, _token) {
        this._view = webviewView;

        webviewView.webview.options = {
            enableScripts: true,
        };

        webviewView.webview.html = getWebviewHtml();

        // Handle messages from webview
        webviewView.webview.onDidReceiveMessage(async (msg) => {
            switch (msg.type) {
                case 'launch-server':
                    launchPythonServer();
                    break;
                case 'select-region':
                    launchRegionSelector(webviewView.webview);
                    break;
                default:
                    // The webview handles API calls directly via fetch
                    break;
            }
        });
    }
}

function launchPythonServer() {
    const config = vscode.workspace.getConfiguration('agentViewer');
    const pythonPath = config.get('pythonPath', 'python');

    // Reuse existing terminal if it's still alive
    if (_agentTerminal) {
        try {
            // If the terminal was disposed, accessing .name throws
            const _name = _agentTerminal.name;
            _agentTerminal.show(true);
            outputChannel.appendLine('Agent Viewer server terminal already open.');
            return;
        } catch {
            _agentTerminal = null;
        }
    }

    _agentTerminal = vscode.window.createTerminal({
        name: 'Agent Viewer Server',
        shellPath: pythonPath,
        shellArgs: ['-m', 'agent_viewer'],
    });
    _agentTerminal.show(true);

    // Track disposal so we know when to create a new one
    const disposable = vscode.window.onDidCloseTerminal(t => {
        if (t === _agentTerminal) {
            _agentTerminal = null;
            disposable.dispose();
        }
    });

    outputChannel.appendLine('Launched Python control server in terminal.');
}

function launchRegionSelector(webview) {
    const config = vscode.workspace.getConfiguration('agentViewer');
    const pythonPath = config.get('pythonPath', 'python');

    const { execFile } = require('child_process');
    // Use workspace folder as cwd so agent_viewer package is importable
    const workspaceFolder = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || __dirname;
    execFile(pythonPath, ['-c', `
import json
from agent_viewer.region_selector import select_region_blocking
r = select_region_blocking()
if r:
    print(json.dumps({"left": r.left, "top": r.top, "width": r.width, "height": r.height}))
else:
    print(json.dumps(null))
`], { timeout: 60000, cwd: workspaceFolder }, (err, stdout) => {
        if (err) {
            outputChannel.appendLine(`Region selector error: ${err.message}`);
            return;
        }
        try {
            const region = JSON.parse(stdout.trim());
            if (region) {
                webview.postMessage({ type: 'region-selected', region });
                outputChannel.appendLine(`Region selected: ${JSON.stringify(region)}`);
            }
        } catch (e) {
            outputChannel.appendLine(`Region parse error: ${e.message}`);
        }
    });
}

// ═══════════════════════════════════════════════════════════════════════
// Webview HTML
// ═══════════════════════════════════════════════════════════════════════

function getWebviewHtml() {
    return /*html*/ `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src http://127.0.0.1:* http://localhost:*; img-src data:;" />
<style>
  :root {
    --bg: var(--vscode-sideBar-background);
    --fg: var(--vscode-sideBar-foreground);
    --input-bg: var(--vscode-input-background);
    --input-fg: var(--vscode-input-foreground);
    --input-border: var(--vscode-input-border);
    --btn-bg: var(--vscode-button-background);
    --btn-fg: var(--vscode-button-foreground);
    --btn-hover: var(--vscode-button-hoverBackground);
    --btn-sec-bg: var(--vscode-button-secondaryBackground);
    --btn-sec-fg: var(--vscode-button-secondaryForeground);
    --badge-bg: var(--vscode-badge-background);
    --badge-fg: var(--vscode-badge-foreground);
    --border: var(--vscode-panel-border, #444);
    --success: #4ec9b0;
    --warning: #cca700;
    --error: #f14c4c;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: var(--vscode-font-family, system-ui);
    font-size: var(--vscode-font-size, 13px);
    color: var(--fg);
    background: var(--bg);
    padding: 10px;
    overflow-y: auto;
  }

  /* ─── Sections ─── */
  .section { margin-bottom: 14px; }
  .section-title {
    font-weight: 600;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 6px;
    opacity: 0.7;
  }

  /* ─── Status indicator ─── */
  .status-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 8px;
    border-radius: 4px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    margin-bottom: 12px;
  }
  .status-dot {
    width: 8px; height: 8px;
    border-radius: 50%;
    background: #888;
    flex-shrink: 0;
  }
  .status-dot.connected { background: var(--success); }
  .status-dot.running { background: var(--success); animation: pulse 1.5s infinite; }
  .status-dot.paused { background: var(--warning); }
  .status-dot.error { background: var(--error); }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.4; }
  }
  .status-text { flex: 1; font-size: 12px; }

  /* ─── Controls ─── */
  label { display: block; font-size: 12px; margin-bottom: 3px; }
  select, input[type="number"], input[type="text"] {
    width: 100%;
    padding: 4px 6px;
    background: var(--input-bg);
    color: var(--input-fg);
    border: 1px solid var(--input-border);
    border-radius: 3px;
    font-size: 12px;
    outline: none;
  }
  select:focus, input:focus { border-color: var(--btn-bg); }

  .row { display: flex; gap: 6px; margin-bottom: 6px; }
  .row > * { flex: 1; }

  /* ─── Buttons ─── */
  button {
    padding: 5px 10px;
    border: none;
    border-radius: 3px;
    font-size: 12px;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
  }
  .btn-primary {
    background: var(--btn-bg);
    color: var(--btn-fg);
  }
  .btn-primary:hover { background: var(--btn-hover); }
  .btn-secondary {
    background: var(--btn-sec-bg);
    color: var(--btn-sec-fg);
  }
  .btn-danger {
    background: var(--error);
    color: #fff;
  }
  .btn-full { width: 100%; }
  .btn-group { display: flex; gap: 4px; margin-top: 6px; }
  .btn-group button { flex: 1; }

  button:disabled { opacity: 0.5; cursor: default; }

  /* ─── Region display ─── */
  .region-info {
    font-size: 11px;
    padding: 4px 6px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 3px;
    margin-top: 4px;
    font-family: var(--vscode-editor-font-family, monospace);
  }

  /* ─── Analysis card ─── */
  .analysis-card {
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 8px;
    margin-top: 6px;
    font-size: 12px;
    max-height: 200px;
    overflow-y: auto;
  }
  .analysis-card h4 {
    font-size: 11px;
    text-transform: uppercase;
    opacity: 0.7;
    margin-bottom: 4px;
  }
  .analysis-card p { margin-bottom: 6px; line-height: 1.4; }
  .actions-list {
    list-style: none;
    padding: 0;
  }
  .actions-list li {
    padding: 3px 0;
    border-bottom: 1px solid var(--border);
    font-size: 11px;
  }
  .actions-list li:last-child { border-bottom: none; }

  /* ─── Approval bar ─── */
  .approval-bar {
    display: none;
    gap: 4px;
    margin-top: 6px;
    padding: 6px;
    border: 1px solid var(--warning);
    border-radius: 4px;
    background: color-mix(in srgb, var(--warning) 10%, transparent);
  }
  .approval-bar.visible { display: flex; }
  .approval-bar button { flex: 1; }

  /* ─── Input bar ─── */
  .input-bar {
    display: none;
    gap: 4px;
    margin-top: 6px;
  }
  .input-bar.visible { display: flex; }
  .input-bar input { flex: 1; }

  /* ─── Log area ─── */
  .log {
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 6px;
    max-height: 150px;
    overflow-y: auto;
    font-family: var(--vscode-editor-font-family, monospace);
    font-size: 11px;
    line-height: 1.5;
    white-space: pre-wrap;
    word-break: break-all;
  }

  /* ─── Screenshot preview ─── */
  .screenshot-preview {
    margin-top: 6px;
    border: 1px solid var(--border);
    border-radius: 4px;
    overflow: hidden;
  }
  .screenshot-preview img {
    width: 100%;
    display: block;
  }
</style>
</head>
<body>

<!-- Status Bar -->
<div class="status-bar">
  <div class="status-dot" id="statusDot"></div>
  <span class="status-text" id="statusText">Disconnected</span>
  <span id="stepCount" style="font-size:11px; opacity:0.7;"></span>
</div>

<!-- Connection -->
<div class="section">
  <div class="section-title">Server</div>
  <div class="row">
    <input type="number" id="port" value="23120" min="1024" max="65535" title="Control server port" />
    <button class="btn-primary" id="btnConnect" onclick="checkConnection()">Connect</button>
  </div>
  <button class="btn-secondary btn-full" style="margin-top:4px;" onclick="launchServer()">Launch Server</button>
</div>

<!-- Region -->
<div class="section">
  <div class="section-title">Capture Region</div>
  <div class="btn-group">
    <button class="btn-primary" onclick="selectRegion()">&#128433; Select with Mouse</button>
    <button class="btn-secondary" onclick="setFullScreen()">Full Screen</button>
  </div>
  <div class="row" style="margin-top:6px;">
    <input type="number" id="regLeft" placeholder="Left" min="0" />
    <input type="number" id="regTop" placeholder="Top" min="0" />
    <input type="number" id="regW" placeholder="Width" min="1" />
    <input type="number" id="regH" placeholder="Height" min="1" />
  </div>
  <button class="btn-secondary btn-full" onclick="setRegionManual()">Apply Region</button>
  <div class="region-info" id="regionInfo">No region set</div>
</div>

<!-- Provider & Mode -->
<div class="section">
  <div class="section-title">Configuration</div>
  <label>Provider</label>
  <select id="provider">
    <option value="anthropic">Anthropic (Claude)</option>
    <option value="openai">OpenAI / Compatible</option>
    <option value="vscode-lm">VS Code Copilot</option>
  </select>
  <label style="margin-top:6px;">Mode</label>
  <select id="mode">
    <option value="step_by_step">Step-by-Step (confirm each)</option>
    <option value="continuous">Continuous (auto-execute)</option>
  </select>
</div>

<!-- Agent Controls -->
<div class="section">
  <div class="section-title">Agent</div>
  <div class="btn-group">
    <button class="btn-primary" id="btnStart" onclick="startAgent()">▶ Start</button>
    <button class="btn-secondary" id="btnPause" onclick="pauseAgent()" disabled>⏸ Pause</button>
    <button class="btn-danger" id="btnStop" onclick="stopAgent()" disabled>⏹ Stop</button>
  </div>
  <button class="btn-secondary btn-full" style="margin-top:6px;" id="btnCapture" onclick="singleCapture()">📸 Single Capture</button>
</div>

<!-- Approval Bar -->
<div class="approval-bar" id="approvalBar">
  <button class="btn-primary" onclick="approve()">✓ Approve</button>
  <button class="btn-danger" onclick="reject()">✗ Reject</button>
</div>

<!-- Input Bar -->
<div class="input-bar" id="inputBar">
  <input type="text" id="userInput" placeholder="Type your answer…" onkeydown="if(event.key==='Enter')sendInput()" />
  <button class="btn-primary" onclick="sendInput()">Send</button>
</div>

<!-- Analysis -->
<div class="section">
  <div class="section-title">Analysis</div>
  <div class="analysis-card" id="analysisCard">
    <p style="opacity:0.5;">No analysis yet.</p>
  </div>
</div>

<!-- Screenshot Preview -->
<div class="section">
  <div class="section-title">Preview</div>
  <div class="screenshot-preview" id="previewContainer" style="display:none;">
    <img id="previewImg" />
  </div>
  <button class="btn-secondary btn-full" style="margin-top:4px;" onclick="refreshPreview()">Refresh Preview</button>
</div>

<!-- Log -->
<div class="section">
  <div class="section-title">Log</div>
  <div class="log" id="logArea">Waiting for connection…</div>
</div>

<script>
const vscode = acquireVsCodeApi();
let BASE = 'http://127.0.0.1:23120';
let pollTimer = null;
let connected = false;

// ─── API helpers ──────────────────────────────────────────────────

async function api(method, path, body) {
  try {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(BASE + path, opts);
    return await res.json();
  } catch (e) {
    return { error: e.message };
  }
}

// ─── Connection ───────────────────────────────────────────────────

async function checkConnection() {
  _autoConnectAttempts = 0; // reset retries on manual connect
  const port = document.getElementById('port').value;
  BASE = 'http://127.0.0.1:' + port;
  const data = await api('GET', '/status');
  if (data.error) {
    setStatus('error', 'Cannot reach server');
    connected = false;
    stopPolling();
  } else {
    connected = true;
    setStatus('connected', 'Connected');
    applyStatus(data);
    startPolling();
  }
}

function launchServer() {
  vscode.postMessage({ type: 'launch-server' });
  appendLog('Launching Python control server…');
  // Auto-connect with retries after launch
  _autoConnectAttempts = 0;
  setTimeout(autoConnect, 2000);
}

// ─── Polling ──────────────────────────────────────────────────────

function startPolling() {
  stopPolling();
  pollTimer = setInterval(pollStatus, 2000);
}

function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
}

async function pollStatus() {
  if (!connected) return;
  const data = await api('GET', '/status');
  if (data.error) {
    setStatus('error', 'Lost connection');
    connected = false;
    stopPolling();
    return;
  }
  applyStatus(data);
}

function applyStatus(data) {
  const state = data.state || 'idle';
  const running = data.running || false;

  // Status dot
  if (state === 'idle') setStatus('connected', 'Idle');
  else if (state === 'paused') setStatus('paused', 'Paused');
  else if (state === 'error') setStatus('error', 'Error');
  else if (running) setStatus('running', capitalize(state));
  else setStatus('connected', capitalize(state));

  // Step count
  document.getElementById('stepCount').textContent = data.step ? 'Step ' + data.step : '';

  // Buttons
  document.getElementById('btnStart').disabled = running;
  document.getElementById('btnPause').disabled = !running || state === 'paused';
  document.getElementById('btnStop').disabled = !running;

  // Region info
  if (data.region) {
    document.getElementById('regionInfo').textContent = data.region;
  }

  // Approval / input bars
  const approvalBar = document.getElementById('approvalBar');
  const inputBar = document.getElementById('inputBar');
  if (state === 'awaiting_approval') {
    approvalBar.classList.add('visible');
  } else {
    approvalBar.classList.remove('visible');
  }
  if (state === 'waiting_user_input') {
    inputBar.classList.add('visible');
  } else {
    inputBar.classList.remove('visible');
  }

  // Analysis
  if (data.last_analysis) {
    renderAnalysis(data.last_analysis);
  }

  // Log
  if (data.log && data.log.length) {
    document.getElementById('logArea').textContent = data.log.join('\\n');
    const logEl = document.getElementById('logArea');
    logEl.scrollTop = logEl.scrollHeight;
  }
}

// ─── Region ────────────────────────────────────────────────────────

async function selectRegion() {
  // Try server-based selector first (works when server is running)
  try {
    const resp = await api('POST', '/region/select');
    if (resp && resp.result === 'selector_launched') {
      appendLog('Region selector opened \u2013 drag on screen to select area.');
      appendLog('Right-click a monitor for full screen. Escape to cancel.');
      // Poll /status until region appears
      pollForRegion();
      return;
    }
  } catch (e) { /* server not running, fall through */ }
  // Fallback: ask extension host to spawn child process
  vscode.postMessage({ type: 'select-region' });
  appendLog('Opening region selector\u2026');
}

async function pollForRegion() {
  const start = Date.now();
  const poll = setInterval(async () => {
    if (Date.now() - start > 60000) { clearInterval(poll); return; }
    try {
      const st = await api('GET', '/status');
      if (st && st.region && st.region !== 'None') {
        clearInterval(poll);
        // Parse region string "Region(x=..., y=..., w=..., h=...)"
        const m = st.region.match(/x=(\d+).*?y=(\d+).*?w=(\d+).*?h=(\d+)/);
        if (m) {
          document.getElementById('regLeft').value = m[1];
          document.getElementById('regTop').value = m[2];
          document.getElementById('regW').value = m[3];
          document.getElementById('regH').value = m[4];
          document.getElementById('regionInfo').textContent = st.region;
          appendLog('Region selected: ' + st.region);
        }
      }
    } catch(e) {}
  }, 500);
}

async function setFullScreen() {
  const data = await api('POST', '/region/full');
  if (data.region) {
    document.getElementById('regionInfo').textContent = data.region;
    appendLog('Set region to full screen.');
  }
}

async function setRegionManual() {
  const left = parseInt(document.getElementById('regLeft').value) || 0;
  const top = parseInt(document.getElementById('regTop').value) || 0;
  const width = parseInt(document.getElementById('regW').value) || 800;
  const height = parseInt(document.getElementById('regH').value) || 600;
  const data = await api('POST', '/region', { left, top, width, height });
  if (data.region) {
    document.getElementById('regionInfo').textContent = data.region;
    appendLog('Region set manually.');
  }
}

// Handle region selection response from extension host
window.addEventListener('message', (event) => {
  const msg = event.data;
  if (msg.type === 'region-selected' && msg.region) {
    const r = msg.region;
    document.getElementById('regLeft').value = r.left;
    document.getElementById('regTop').value = r.top;
    document.getElementById('regW').value = r.width;
    document.getElementById('regH').value = r.height;
    // Also send to server
    api('POST', '/region', r).then(data => {
      if (data.region) {
        document.getElementById('regionInfo').textContent = data.region;
        appendLog('Region selected & applied.');
      }
    });
  }
});

// ─── Agent controls ───────────────────────────────────────────────

async function startAgent() {
  const provider = document.getElementById('provider').value;
  const mode = document.getElementById('mode').value;
  const data = await api('POST', '/start', { provider, mode });
  if (data.result === 'ok') {
    appendLog('Agent started.');
    startPolling();
  } else {
    appendLog('Start failed: ' + (data.result || data.error));
  }
}

async function pauseAgent() {
  await api('POST', '/pause');
  appendLog('Agent paused.');
}

async function stopAgent() {
  await api('POST', '/stop');
  appendLog('Agent stopped.');
}

async function approve() {
  await api('POST', '/approve');
  appendLog('Actions approved.');
}

async function reject() {
  await api('POST', '/reject', { reason: 'User rejected from VS Code panel' });
  appendLog('Actions rejected.');
}

async function sendInput() {
  const input = document.getElementById('userInput');
  const text = input.value.trim();
  if (!text) return;
  await api('POST', '/input', { text });
  input.value = '';
  appendLog('Sent: ' + text);
}

async function singleCapture() {
  appendLog('Capturing…');
  const data = await api('POST', '/capture');
  if (data.analysis) {
    renderAnalysis(data.analysis);
    appendLog('Single capture complete.');
  } else {
    appendLog('Capture failed: ' + (data.error || 'unknown'));
  }
  refreshPreview();
}

// ─── Preview ──────────────────────────────────────────────────────

async function refreshPreview() {
  const data = await api('GET', '/screenshot');
  if (data.image) {
    const img = document.getElementById('previewImg');
    img.src = 'data:image/png;base64,' + data.image;
    document.getElementById('previewContainer').style.display = 'block';
  }
}

// ─── Analysis rendering ──────────────────────────────────────────

function renderAnalysis(a) {
  const card = document.getElementById('analysisCard');
  let html = '';
  if (a.observation) {
    html += '<h4>Observation</h4><p>' + esc(a.observation) + '</p>';
  }
  if (a.diagnosis) {
    html += '<h4>Diagnosis</h4><p>' + esc(a.diagnosis) + '</p>';
  }
  if (a.proposed_actions && a.proposed_actions.length) {
    html += '<h4>Proposed Actions</h4><ul class="actions-list">';
    a.proposed_actions.forEach((act, i) => {
      html += '<li>' + (i + 1) + '. ' + esc(JSON.stringify(act)) + '</li>';
    });
    html += '</ul>';
  }
  if (a.confidence != null) {
    html += '<h4>Confidence</h4><p>' + (a.confidence * 100).toFixed(0) + '%</p>';
  }
  if (a.user_question) {
    html += '<h4>AI Question</h4><p>' + esc(a.user_question) + '</p>';
  }
  card.innerHTML = html || '<p style="opacity:0.5;">No analysis yet.</p>';
}

// ─── Helpers ─────────────────────────────────────────────────────

function setStatus(cls, text) {
  const dot = document.getElementById('statusDot');
  dot.className = 'status-dot ' + cls;
  document.getElementById('statusText').textContent = text;
}

function capitalize(s) {
  return s.replace(/_/g, ' ').replace(/\\b\\w/g, c => c.toUpperCase());
}

function esc(s) {
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}

function appendLog(msg) {
  const log = document.getElementById('logArea');
  const ts = new Date().toLocaleTimeString();
  log.textContent += '\\n[' + ts + '] ' + msg;
  log.scrollTop = log.scrollHeight;
}

// ─── Auto-connect with retry ─────────────────────────────────────

let _autoConnectAttempts = 0;
const _MAX_AUTO_RETRIES = 10;

async function autoConnect() {
  const port = document.getElementById('port').value;
  BASE = 'http://127.0.0.1:' + port;
  const data = await api('GET', '/status');
  if (data.error) {
    _autoConnectAttempts++;
    if (_autoConnectAttempts === 1) {
      // First failure — ask extension host to launch the server
      appendLog('Server not reachable, launching automatically…');
      vscode.postMessage({ type: 'launch-server' });
    }
    if (_autoConnectAttempts <= _MAX_AUTO_RETRIES) {
      const delay = Math.min(1000 + _autoConnectAttempts * 500, 4000);
      setStatus('error', 'Connecting… (attempt ' + _autoConnectAttempts + ')');
      setTimeout(autoConnect, delay);
    } else {
      setStatus('error', 'Cannot reach server');
      appendLog('Auto-connect failed after ' + _MAX_AUTO_RETRIES + ' attempts. Use "Launch Server" and "Connect" manually.');
    }
  } else {
    _autoConnectAttempts = 0;
    connected = true;
    setStatus('connected', 'Connected');
    applyStatus(data);
    startPolling();
    appendLog('Auto-connected to server on port ' + port + '.');
  }
}

// Start auto-connect immediately
autoConnect();
</script>

</body>
</html>`;
}

// ═══════════════════════════════════════════════════════════════════════
// Copilot Bridge HTTP Server (unchanged logic)
// ═══════════════════════════════════════════════════════════════════════

function startServer() {
    if (server) {
        outputChannel.appendLine('Bridge server is already running.');
        return;
    }

    const config = vscode.workspace.getConfiguration('agentViewerBridge');
    const port = config.get('port', 23119);

    server = http.createServer(async (req, res) => {
        const origin = req.headers['origin'] || '';

        // Reject non-localhost origins
        if (!isLocalhostOrigin(origin)) {
            res.writeHead(403, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ error: 'forbidden: origin not allowed' }));
            return;
        }

        res.setHeader('Access-Control-Allow-Origin', corsOrigin(origin));
        res.setHeader('Vary', 'Origin');
        res.setHeader('Access-Control-Allow-Methods', 'POST, GET, OPTIONS');
        res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

        if (req.method === 'OPTIONS') {
            res.writeHead(204);
            res.end();
            return;
        }

        if (req.method === 'GET' && req.url === '/v1/health') {
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify({ status: 'ok', provider: 'vscode-lm' }));
            return;
        }

        if (req.method === 'GET' && req.url === '/v1/models') {
            try {
                const models = await listModels();
                res.writeHead(200, { 'Content-Type': 'application/json' });
                res.end(JSON.stringify({ models }));
            } catch (err) {
                sendError(res, 500, err.message);
            }
            return;
        }

        if (req.method === 'POST' && req.url === '/v1/analyze') {
            let body = '';
            req.on('data', chunk => { body += chunk; });
            req.on('end', async () => {
                try {
                    const payload = JSON.parse(body);
                    const result = await handleAnalyze(payload);
                    res.writeHead(200, { 'Content-Type': 'application/json' });
                    res.end(JSON.stringify(result));
                } catch (err) {
                    outputChannel.appendLine(`Error: ${err.message}`);
                    sendError(res, 500, err.message);
                }
            });
            return;
        }

        // ── VS Code command execution ────────────────────────────────
        if (req.method === 'POST' && req.url === '/v1/vscode/command') {
            let body = '';
            req.on('data', chunk => { body += chunk; });
            req.on('end', async () => {
                try {
                    const payload = JSON.parse(body);
                    const cmd = payload.command;
                    const args = payload.args || [];
                    if (!cmd) { sendError(res, 400, 'Missing "command"'); return; }
                    outputChannel.appendLine(`Executing VS Code command: ${cmd}`);
                    const result = await vscode.commands.executeCommand(cmd, ...args);
                    res.writeHead(200, { 'Content-Type': 'application/json' });
                    res.end(JSON.stringify({ result: result ?? null }));
                } catch (err) {
                    outputChannel.appendLine(`Command error: ${err.message}`);
                    sendError(res, 500, err.message);
                }
            });
            return;
        }

        // ── VS Code editor state ────────────────────────────────────
        if (req.method === 'GET' && req.url === '/v1/vscode/state') {
            try {
                const editor = vscode.window.activeTextEditor;
                const terminals = vscode.window.terminals.map(t => ({
                    name: t.name,
                    processId: t.processId,
                }));
                const state = {
                    activeFile: editor ? editor.document.uri.fsPath : null,
                    languageId: editor ? editor.document.languageId : null,
                    lineCount: editor ? editor.document.lineCount : null,
                    cursorLine: editor ? editor.selection.active.line : null,
                    cursorChar: editor ? editor.selection.active.character : null,
                    selectedText: editor ? editor.document.getText(editor.selection) : null,
                    isDirty: editor ? editor.document.isDirty : null,
                    visibleEditors: vscode.window.visibleTextEditors.map(e => e.document.uri.fsPath),
                    terminals,
                    workspaceFolders: (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath),
                };
                res.writeHead(200, { 'Content-Type': 'application/json' });
                res.end(JSON.stringify(state));
            } catch (err) {
                sendError(res, 500, err.message);
            }
            return;
        }

        // ── VS Code file operations ─────────────────────────────────
        if (req.method === 'POST' && req.url === '/v1/vscode/file') {
            let body = '';
            req.on('data', chunk => { body += chunk; });
            req.on('end', async () => {
                try {
                    const payload = JSON.parse(body);
                    const action = payload.action; // "open", "read", "readLine"
                    const filePath = payload.path;

                    if (action === 'open' && filePath) {
                        const doc = await vscode.workspace.openTextDocument(filePath);
                        await vscode.window.showTextDocument(doc);
                        res.writeHead(200, { 'Content-Type': 'application/json' });
                        res.end(JSON.stringify({ result: 'opened', path: doc.uri.fsPath }));
                    } else if (action === 'read' && filePath) {
                        const doc = await vscode.workspace.openTextDocument(filePath);
                        const startLine = payload.startLine || 0;
                        const endLine = payload.endLine || doc.lineCount;
                        const lines = [];
                        for (let i = startLine; i < Math.min(endLine, doc.lineCount); i++) {
                            lines.push(doc.lineAt(i).text);
                        }
                        res.writeHead(200, { 'Content-Type': 'application/json' });
                        res.end(JSON.stringify({ result: 'ok', lines, lineCount: doc.lineCount }));
                    } else {
                        sendError(res, 400, 'Unknown file action or missing path');
                    }
                } catch (err) {
                    sendError(res, 500, err.message);
                }
            });
            return;
        }

        // ── List available VS Code commands (subset) ─────────────────
        if (req.method === 'GET' && req.url === '/v1/vscode/commands') {
            try {
                const cmds = await vscode.commands.getCommands(true);
                // Return a filtered subset to avoid overwhelming the caller
                res.writeHead(200, { 'Content-Type': 'application/json' });
                res.end(JSON.stringify({ count: cmds.length, commands: cmds.slice(0, 500) }));
            } catch (err) {
                sendError(res, 500, err.message);
            }
            return;
        }

        sendError(res, 404, 'Not found');
    });

    server.listen(port, '127.0.0.1', () => {
        outputChannel.appendLine(`Bridge server listening on http://127.0.0.1:${port}`);
        vscode.window.showInformationMessage(`Agent Viewer bridge running on port ${port}`);
    });

    server.on('error', (err) => {
        outputChannel.appendLine(`Server error: ${err.message}`);
        vscode.window.showErrorMessage(`Agent Viewer bridge error: ${err.message}`);
        server = null;
    });
}

function stopServer() {
    if (server) {
        server.close();
        server = null;
        outputChannel.appendLine('Bridge server stopped.');
        vscode.window.showInformationMessage('Agent Viewer bridge stopped.');
    }
}

function sendError(res, code, message) {
    res.writeHead(code, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ error: message }));
}

// ─── VS Code LM API integration ─────────────────────────────────────

async function listModels() {
    const models = await vscode.lm.selectChatModels({});
    return models.map(m => ({
        id: m.id,
        name: m.name,
        vendor: m.vendor,
        family: m.family,
        version: m.version,
        maxInputTokens: m.maxInputTokens,
    }));
}

async function handleAnalyze(payload) {
    const { system_prompt, messages, model: requestedModel, max_tokens } = payload;

    const selector = {};
    if (requestedModel) {
        selector.family = requestedModel;
    }

    let models = await vscode.lm.selectChatModels(selector);
    if (!models || models.length === 0) {
        models = await vscode.lm.selectChatModels({});
    }
    if (!models || models.length === 0) {
        throw new Error(
            'No language models available. Make sure GitHub Copilot is installed and signed in.'
        );
    }

    const chatModel = models[0];
    outputChannel.appendLine(`Using model: ${chatModel.id} (${chatModel.name})`);

    const lmMessages = [];

    if (system_prompt) {
        lmMessages.push(
            vscode.LanguageModelChatMessage.User(`[SYSTEM INSTRUCTIONS]\n${system_prompt}\n[END SYSTEM INSTRUCTIONS]`)
        );
    }

    for (const msg of (messages || [])) {
        if (msg.role === 'user') {
            if (typeof msg.content === 'string') {
                lmMessages.push(vscode.LanguageModelChatMessage.User(msg.content));
            } else if (Array.isArray(msg.content)) {
                // Build multi-part message with text + image parts
                const contentParts = [];
                for (const part of msg.content) {
                    if (part.type === 'text') {
                        contentParts.push(new vscode.LanguageModelTextPart(part.text));
                    } else if (part.type === 'image_base64' || part.type === 'image_url') {
                        if (part.data) {
                            try {
                                const imageBytes = Buffer.from(part.data, 'base64');
                                const mime = part.media_type || 'image/png';
                                contentParts.push(vscode.LanguageModelDataPart.image(imageBytes, mime));
                                outputChannel.appendLine(`Attached image (${(imageBytes.length / 1024).toFixed(0)} KB, ${mime})`);
                            } catch (imgErr) {
                                outputChannel.appendLine(`Failed to attach image: ${imgErr.message}`);
                                contentParts.push(new vscode.LanguageModelTextPart('[Image could not be decoded]'));
                            }
                        } else {
                            contentParts.push(new vscode.LanguageModelTextPart('[Image reference without data]'));
                        }
                    }
                }
                lmMessages.push(vscode.LanguageModelChatMessage.User(contentParts));
            }
        } else if (msg.role === 'assistant') {
            const text = typeof msg.content === 'string' ? msg.content : JSON.stringify(msg.content);
            lmMessages.push(vscode.LanguageModelChatMessage.Assistant(text));
        }
    }

    const response = await chatModel.sendRequest(
        lmMessages,
        { maxTokens: max_tokens || 4096 },
        new vscode.CancellationTokenSource().token,
    );

    let fullText = '';
    for await (const chunk of response.text) {
        fullText += chunk;
    }

    outputChannel.appendLine(`Response length: ${fullText.length} chars`);
    return { text: fullText, content: fullText };
}

module.exports = { activate, deactivate };
