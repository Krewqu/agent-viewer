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

    // Register Language Model Tools for Copilot integration
    context.subscriptions.push(
        vscode.lm.registerTool('agentViewer_see', new AgentViewerSeeTool()),
        vscode.lm.registerTool('agentViewer_act', new AgentViewerActTool()),
        vscode.lm.registerTool('agentViewer_auto', new AgentViewerAutoTool()),
    );
    outputChannel.appendLine('Registered Copilot tools: agentViewer_see, agentViewer_act, agentViewer_auto');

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
        shellArgs: ['-m', 'agent_viewer', '--provider', 'vscode-lm'],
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
// Language Model Tools – Copilot can call these directly
// ═══════════════════════════════════════════════════════════════════════

/**
 * Make an HTTP request to the Agent Viewer control server.
 * Returns parsed JSON or { error: "..." }.
 */
function agentViewerFetch(method, path, body) {
    return new Promise((resolve) => {
        const config = vscode.workspace.getConfiguration('agentViewer');
        const port = config.get('controlPort', 23120);
        const postData = body ? JSON.stringify(body) : '';
        const opts = {
            hostname: '127.0.0.1',
            port,
            path,
            method,
            headers: {
                'Content-Type': 'application/json',
                'Content-Length': Buffer.byteLength(postData),
            },
        };
        const req = http.request(opts, (res) => {
            let data = '';
            res.on('data', chunk => data += chunk);
            res.on('end', () => {
                try { resolve(JSON.parse(data)); }
                catch { resolve({ error: 'Invalid JSON response', raw: data.substring(0, 500) }); }
            });
        });
        req.on('error', (err) => resolve({ error: err.message }));
        req.setTimeout(120000, () => { req.destroy(); resolve({ error: 'Request timed out (120s)' }); });
        if (postData) req.write(postData);
        req.end();
    });
}

/**
 * Ensure the Agent Viewer server is running, auto-launching if needed.
 */
async function ensureServerRunning() {
    const status = await agentViewerFetch('GET', '/status');
    if (!status.error) return true;

    outputChannel.appendLine('Agent Viewer server not reachable, auto-launching…');
    launchPythonServer();
    for (let i = 0; i < 15; i++) {
        await new Promise(r => setTimeout(r, 2000));
        const retry = await agentViewerFetch('GET', '/status');
        if (!retry.error) {
            outputChannel.appendLine('Agent Viewer server is now running.');
            return true;
        }
    }
    outputChannel.appendLine('Failed to auto-start Agent Viewer server.');
    return false;
}

/**
 * Ensure a capture region is set (defaults to full screen).
 */
async function ensureRegionSet() {
    const status = await agentViewerFetch('GET', '/status');
    if (!status.region || status.region === 'None') {
        await agentViewerFetch('POST', '/region/full', {});
    }
}

/**
 * Tool: See the screen — captures and returns AI analysis.
 */
class AgentViewerSeeTool {
    async invoke(options, _token) {
        const target = options.input?.target || '';

        if (!(await ensureServerRunning())) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(
                    'Error: Agent Viewer server is not running and could not be started. ' +
                    'Run "Agent Viewer: Start Control Server" from the command palette.'
                ),
            ]);
        }

        outputChannel.appendLine(`agentViewer_see: ${target || '(current region)'}`);

        let result;
        if (target) {
            result = await agentViewerFetch('POST', '/scan', { target });
        } else {
            await ensureRegionSet();
            result = await agentViewerFetch('POST', '/capture', {});
        }

        if (result.error) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Error: ${result.error}`),
            ]);
        }

        const analysis = result.analysis || result;
        let text = '';
        if (analysis.observation || analysis.summary) {
            text += `**Screen observation:**\n${analysis.observation || analysis.summary}\n\n`;
        }
        if (analysis.proposed_actions?.length) {
            text += '**Proposed actions (with absolute screen coordinates):**\n';
            for (const a of analysis.proposed_actions) {
                const coords = a.x != null ? ` at (${a.x}, ${a.y})` : '';
                text += `- [${a.action}]${coords}: ${a.description || ''}\n`;
            }
            text += '\n';
        }
        if (analysis.confidence != null) {
            text += `Confidence: ${(analysis.confidence * 100).toFixed(0)}%\n`;
        }
        if (analysis.diagnosis) {
            text += `\nDiagnosis: ${analysis.diagnosis}\n`;
        }

        outputChannel.appendLine(`agentViewer_see: analysis returned (${text.length} chars)`);
        return new vscode.LanguageModelToolResult([
            new vscode.LanguageModelTextPart(text || JSON.stringify(analysis, null, 2)),
        ]);
    }
}

/**
 * Tool: Perform a desktop action (click, type, hotkey, focus, etc.).
 */
class AgentViewerActTool {
    async invoke(options, _token) {
        const input = options.input || {};

        if (!(await ensureServerRunning())) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart('Error: Agent Viewer server is not running.'),
            ]);
        }

        const { action, ...params } = input;
        outputChannel.appendLine(`agentViewer_act: ${action} ${JSON.stringify(params)}`);

        // Handle focus_window via dedicated endpoint
        if (action === 'focus_window') {
            const result = await agentViewerFetch('POST', '/focus', {
                title: params.title || '',
                pid: params.pid || 0,
                exe: params.exe || '',
            });
            const msg = result.success
                ? `Focused window: ${result.details}`
                : `Focus failed: ${result.details || result.error}`;
            outputChannel.appendLine(`agentViewer_act: ${msg}`);
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(msg),
            ]);
        }

        // list_windows → GET /list_windows (no body needed)
        if (action === 'list_windows') {
            const result = await agentViewerFetch('GET', '/list_windows');
            if (result.error) {
                return new vscode.LanguageModelToolResult([
                    new vscode.LanguageModelTextPart(`Error: ${result.error}`),
                ]);
            }
            const windows = result.windows || [];
            let text = `Found ${windows.length} windows:\n`;
            for (const w of windows) {
                text += `- "${w.title}" (pid=${w.pid}, exe=${w.exe})\n`;
            }
            outputChannel.appendLine(`agentViewer_act: list_windows → ${windows.length} windows`);
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(text),
            ]);
        }

        // read_text → POST /read_text (returns actual text content)
        if (action === 'read_text') {
            const result = await agentViewerFetch('POST', '/read_text', {});
            if (result.error) {
                return new vscode.LanguageModelToolResult([
                    new vscode.LanguageModelTextPart(`Error reading text: ${result.error}`),
                ]);
            }
            const text = result.text || '';
            outputChannel.appendLine(`agentViewer_act: read_text → ${text.length} chars`);
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Text content (${text.length} chars):\n${text}`),
            ]);
        }

        // get_clipboard → GET /clipboard (returns clipboard content)
        if (action === 'get_clipboard') {
            const result = await agentViewerFetch('GET', '/clipboard');
            if (result.error) {
                return new vscode.LanguageModelToolResult([
                    new vscode.LanguageModelTextPart(`Error: ${result.error}`),
                ]);
            }
            outputChannel.appendLine(`agentViewer_act: get_clipboard → ${(result.text || '').length} chars`);
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Clipboard content:\n${result.text || ''}`),
            ]);
        }

        // set_clipboard → POST /clipboard with text
        if (action === 'set_clipboard') {
            const result = await agentViewerFetch('POST', '/clipboard', { text: params.text || '' });
            if (result.error) {
                return new vscode.LanguageModelToolResult([
                    new vscode.LanguageModelTextPart(`Error: ${result.error}`),
                ]);
            }
            outputChannel.appendLine(`agentViewer_act: set_clipboard → ${result.length} chars`);
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Clipboard set (${result.length} chars).`),
            ]);
        }

        // All other actions go through /action
        const payload = { action, ...params };
        const result = await agentViewerFetch('POST', '/action', payload);

        if (result.error) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Error: ${result.error}`),
            ]);
        }

        const msg = `Action "${action}" executed. ${result.details || result.result || 'Success'}`;
        outputChannel.appendLine(`agentViewer_act: ${msg}`);
        return new vscode.LanguageModelToolResult([
            new vscode.LanguageModelTextPart(msg),
        ]);
    }
}

/**
 * Tool: Run autonomous multi-step goal.
 */
class AgentViewerAutoTool {
    async invoke(options, _token) {
        const { target, goal, max_steps } = options.input || {};

        if (!goal) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart('Error: "goal" parameter is required.'),
            ]);
        }

        if (!(await ensureServerRunning())) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart('Error: Agent Viewer server is not running.'),
            ]);
        }

        outputChannel.appendLine(`agentViewer_auto: target="${target || ''}" goal="${goal}" steps=${max_steps || 5}`);

        const result = await agentViewerFetch('POST', '/auto', {
            target: target || '',
            goal,
            max_steps: max_steps || 5,
            sync: true,
        });

        if (result.error) {
            return new vscode.LanguageModelToolResult([
                new vscode.LanguageModelTextPart(`Auto mode error: ${result.error}`),
            ]);
        }

        let text = `Auto mode completed: ${result.steps_completed || '?'} steps.\n`;
        if (result.final_analysis) {
            const fa = result.final_analysis;
            if (fa.observation || fa.summary) {
                text += `\nFinal state: ${fa.observation || fa.summary}\n`;
            }
        }
        if (result.history?.length) {
            text += '\nStep history:\n';
            for (const step of result.history) {
                if (step.analysis?.observation) {
                    text += `- Step ${step.step}: ${step.analysis.observation.substring(0, 150)}…\n`;
                }
            }
        }

        outputChannel.appendLine(`agentViewer_auto: completed`);
        return new vscode.LanguageModelToolResult([
            new vscode.LanguageModelTextPart(text),
        ]);
    }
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
    --info: #3794ff;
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

  /* ─── Collapsible sections ─── */
  .section-header {
    display: flex;
    align-items: center;
    cursor: pointer;
    user-select: none;
    gap: 4px;
  }
  .section-header .chevron {
    font-size: 10px;
    transition: transform 0.15s;
    opacity: 0.6;
  }
  .section-header.collapsed .chevron {
    transform: rotate(-90deg);
  }
  .section-body {
    overflow: hidden;
    transition: max-height 0.2s ease;
  }
  .section-body.collapsed {
    max-height: 0 !important;
    overflow: hidden;
  }

  /* ─── Status bar ─── */
  .status-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 8px;
    border-radius: 4px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    margin-bottom: 8px;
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

  /* ─── Active window badge ─── */
  .active-window-bar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 4px 8px;
    border-radius: 4px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    margin-bottom: 8px;
    font-size: 11px;
  }
  .active-window-bar .aw-icon {
    opacity: 0.6;
    flex-shrink: 0;
  }
  .active-window-bar .aw-title {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--vscode-editor-font-family, monospace);
  }
  .bridge-badge {
    font-size: 10px;
    padding: 1px 5px;
    border-radius: 3px;
    background: var(--badge-bg);
    color: var(--badge-fg);
    flex-shrink: 0;
  }
  .bridge-badge.ok { background: color-mix(in srgb, var(--success) 30%, transparent); color: var(--success); }
  .bridge-badge.down { background: color-mix(in srgb, var(--error) 30%, transparent); color: var(--error); }

  /* ─── Controls ─── */
  label { display: block; font-size: 12px; margin-bottom: 3px; }
  select, input[type="number"], input[type="text"], textarea {
    width: 100%;
    padding: 4px 6px;
    background: var(--input-bg);
    color: var(--input-fg);
    border: 1px solid var(--input-border);
    border-radius: 3px;
    font-size: 12px;
    outline: none;
    font-family: inherit;
  }
  textarea {
    resize: vertical;
    min-height: 48px;
    line-height: 1.4;
  }
  select:focus, input:focus, textarea:focus { border-color: var(--btn-bg); }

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
  .btn-primary { background: var(--btn-bg); color: var(--btn-fg); }
  .btn-primary:hover { background: var(--btn-hover); }
  .btn-secondary { background: var(--btn-sec-bg); color: var(--btn-sec-fg); }
  .btn-danger { background: var(--error); color: #fff; }
  .btn-auto {
    background: linear-gradient(135deg, #3794ff, #9b59b6);
    color: #fff;
    font-weight: 600;
  }
  .btn-auto:hover { filter: brightness(1.1); }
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

  /* ─── Confidence bar ─── */
  .confidence-container {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
  }
  .confidence-bar-bg {
    flex: 1;
    height: 6px;
    background: var(--input-bg);
    border-radius: 3px;
    overflow: hidden;
    border: 1px solid var(--border);
  }
  .confidence-bar-fill {
    height: 100%;
    border-radius: 3px;
    transition: width 0.3s, background 0.3s;
  }
  .confidence-pct {
    font-size: 11px;
    font-weight: 600;
    min-width: 36px;
    text-align: right;
  }

  /* ─── Analysis card ─── */
  .analysis-card {
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 8px;
    margin-top: 6px;
    font-size: 12px;
    max-height: 280px;
    overflow-y: auto;
  }
  .analysis-card h4 {
    font-size: 11px;
    text-transform: uppercase;
    opacity: 0.7;
    margin-bottom: 4px;
  }
  .analysis-card p { margin-bottom: 6px; line-height: 1.4; }

  /* ─── Action cards ─── */
  .action-item {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 5px 6px;
    margin-bottom: 3px;
    border-radius: 3px;
    background: color-mix(in srgb, var(--bg) 60%, var(--input-bg));
    border: 1px solid var(--border);
    font-size: 11px;
    line-height: 1.4;
  }
  .action-num {
    background: var(--badge-bg);
    color: var(--badge-fg);
    border-radius: 50%;
    width: 18px; height: 18px;
    display: flex; align-items: center; justify-content: center;
    font-size: 10px;
    font-weight: 600;
    flex-shrink: 0;
  }
  .action-body { flex: 1; }
  .action-type {
    font-weight: 600;
    color: var(--info);
    font-family: var(--vscode-editor-font-family, monospace);
  }
  .action-desc { opacity: 0.85; }
  .action-coords {
    font-family: var(--vscode-editor-font-family, monospace);
    font-size: 10px;
    opacity: 0.6;
  }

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

  /* ─── Auto mode progress ─── */
  .auto-progress {
    display: none;
    margin-top: 6px;
    padding: 6px 8px;
    border: 1px solid var(--info);
    border-radius: 4px;
    background: color-mix(in srgb, var(--info) 8%, transparent);
    font-size: 11px;
  }
  .auto-progress.visible { display: block; }
  .auto-progress .auto-step {
    font-weight: 600;
    color: var(--info);
  }

  /* ─── Utility ─── */
  .mb-4 { margin-bottom: 4px; }
  .mb-6 { margin-bottom: 6px; }
  .mt-4 { margin-top: 4px; }
  .mt-6 { margin-top: 6px; }
  .text-dim { opacity: 0.6; }
  .text-sm { font-size: 11px; }
  .mono { font-family: var(--vscode-editor-font-family, monospace); }
</style>
</head>
<body>

<!-- Status Bar -->
<div class="status-bar">
  <div class="status-dot" id="statusDot"></div>
  <span class="status-text" id="statusText">Disconnected</span>
  <span id="stepCount" style="font-size:11px; opacity:0.7;"></span>
</div>

<!-- Active Window Bar -->
<div class="active-window-bar" id="activeWindowBar" style="display:none;">
  <span class="aw-icon">&#128065;</span>
  <span class="aw-title" id="activeWindowTitle" title="Currently focused window">—</span>
  <span class="bridge-badge" id="bridgeBadge" title="VS Code LM Bridge status">bridge</span>
</div>

<!-- Server Connection -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Server</span>
  </div>
  <div class="section-body">
    <div class="row" style="margin-top:6px;">
      <input type="number" id="port" value="23120" min="1024" max="65535" title="Control server port" />
      <button class="btn-primary" id="btnConnect" onclick="checkConnection()">Connect</button>
    </div>
    <button class="btn-secondary btn-full" style="margin-top:4px;" onclick="launchServer()">Launch Server</button>
  </div>
</div>

<!-- Window Management -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Window Focus</span>
  </div>
  <div class="section-body">
    <div class="row" style="margin-top:6px;">
      <input type="text" id="focusTarget" placeholder="Window title (e.g. Firefox)" />
      <button class="btn-primary" onclick="focusWindow()">Focus</button>
    </div>
    <div class="text-sm text-dim mt-4">Always focus a window before typing or hotkeys.</div>
  </div>
</div>

<!-- Region -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Capture Region</span>
  </div>
  <div class="section-body" style="margin-top:6px;">
    <div class="row mb-4">
      <input type="text" id="scanTarget" placeholder="App name for Scan…" title="Leave blank for manual region" />
      <button class="btn-primary" onclick="scanTarget()">Scan</button>
    </div>
    <div class="btn-group mb-4">
      <button class="btn-secondary" onclick="selectRegion()">&#128433; Select</button>
      <button class="btn-secondary" onclick="setFullScreen()">Full Screen</button>
    </div>
    <div class="row">
      <input type="number" id="regLeft" placeholder="Left" min="0" />
      <input type="number" id="regTop" placeholder="Top" min="0" />
      <input type="number" id="regW" placeholder="Width" min="1" />
      <input type="number" id="regH" placeholder="Height" min="1" />
    </div>
    <button class="btn-secondary btn-full" onclick="setRegionManual()">Apply Manual</button>
    <div class="region-info" id="regionInfo">No region set</div>
  </div>
</div>

<!-- Auto Mode -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Auto Mode</span>
  </div>
  <div class="section-body" style="margin-top:6px;">
    <label>Target App</label>
    <input type="text" id="autoTarget" placeholder="e.g. Firefox, Power BI…" class="mb-4" />
    <label>Goal</label>
    <textarea id="autoGoal" placeholder="Describe what you want the agent to do…" rows="2" class="mb-4"></textarea>
    <div class="row mb-4">
      <div>
        <label>Steps</label>
        <input type="number" id="autoSteps" value="5" min="1" max="50" />
      </div>
      <div>
        <label>Confidence</label>
        <input type="number" id="autoConfidence" value="0.40" min="0" max="1" step="0.05" />
      </div>
    </div>
    <button class="btn-auto btn-full" id="btnAutoRun" onclick="runAutoMode()">&#9889; Run Auto Mode</button>
    <button class="btn-danger btn-full mt-4" id="btnAutoStop" onclick="stopAutoMode()" style="display:none;">Stop Auto</button>
    <div class="auto-progress" id="autoProgress">
      <span class="auto-step" id="autoStepText">Step 0/5</span>
      <span id="autoStatusText"> — Running…</span>
    </div>
  </div>
</div>

<!-- Provider & Mode -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Configuration</span>
  </div>
  <div class="section-body" style="margin-top:6px;">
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
</div>

<!-- Agent Controls -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Agent</span>
  </div>
  <div class="section-body" style="margin-top:6px;">
    <div class="btn-group">
      <button class="btn-primary" id="btnStart" onclick="startAgent()">&#9654; Start</button>
      <button class="btn-secondary" id="btnPause" onclick="pauseAgent()" disabled>&#9208; Pause</button>
      <button class="btn-danger" id="btnStop" onclick="stopAgent()" disabled>&#9209; Stop</button>
    </div>
    <button class="btn-secondary btn-full mt-6" id="btnCapture" onclick="singleCapture()">&#128248; Single Capture</button>
  </div>
</div>

<!-- Approval Bar -->
<div class="approval-bar" id="approvalBar">
  <button class="btn-primary" onclick="approve()">&#10003; Approve</button>
  <button class="btn-danger" onclick="reject()">&#10007; Reject</button>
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
    <p style="opacity:0.5;">No analysis yet. Use Single Capture or start the Agent.</p>
  </div>
</div>

<!-- Screenshot Preview -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Preview</span>
  </div>
  <div class="section-body">
    <div class="screenshot-preview" id="previewContainer" style="display:none;">
      <img id="previewImg" />
    </div>
    <button class="btn-secondary btn-full mt-4" onclick="refreshPreview()">Refresh Preview</button>
  </div>
</div>

<!-- Log -->
<div class="section">
  <div class="section-header" onclick="toggleSection(this)">
    <span class="chevron">&#9660;</span>
    <span class="section-title" style="margin-bottom:0;">Log</span>
  </div>
  <div class="section-body">
    <div class="log" id="logArea">Waiting for connection…</div>
    <button class="btn-secondary btn-full mt-4" onclick="clearLog()">Clear Log</button>
  </div>
</div>

<script>
const vscode = acquireVsCodeApi();
let BASE = 'http://127.0.0.1:23120';
let pollTimer = null;
let connected = false;
let autoRunning = false;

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

// ─── Collapsible sections ─────────────────────────────────────────

function toggleSection(header) {
  header.classList.toggle('collapsed');
  const body = header.nextElementSibling;
  body.classList.toggle('collapsed');
}

// ─── Connection ───────────────────────────────────────────────────

async function checkConnection() {
  _autoConnectAttempts = 0;
  const port = document.getElementById('port').value;
  BASE = 'http://127.0.0.1:' + port;
  const data = await api('GET', '/status');
  if (data.error) {
    setStatus('error', 'Cannot reach server');
    connected = false;
    stopPolling();
    document.getElementById('activeWindowBar').style.display = 'none';
  } else {
    connected = true;
    setStatus('connected', 'Connected');
    applyStatus(data);
    startPolling();
    document.getElementById('activeWindowBar').style.display = 'flex';
    checkBridge();
    pollActiveWindow();
  }
}

function launchServer() {
  vscode.postMessage({ type: 'launch-server' });
  appendLog('Launching Python control server…');
  _autoConnectAttempts = 0;
  setTimeout(autoConnect, 2000);
}

// ─── Polling ──────────────────────────────────────────────────────

function startPolling() {
  stopPolling();
  pollTimer = setInterval(() => {
    pollStatus();
    pollActiveWindow();
  }, 2000);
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
    document.getElementById('activeWindowBar').style.display = 'none';
    return;
  }
  applyStatus(data);
}

async function pollActiveWindow() {
  if (!connected) return;
  try {
    const data = await api('GET', '/active_window');
    if (data && data.title) {
      document.getElementById('activeWindowTitle').textContent = data.title;
      document.getElementById('activeWindowTitle').title = data.title;
    } else {
      document.getElementById('activeWindowTitle').textContent = '(unknown)';
    }
  } catch(e) {}
}

async function checkBridge() {
  try {
    const res = await fetch('http://127.0.0.1:23119/v1/health', { method: 'GET' });
    const data = await res.json();
    const badge = document.getElementById('bridgeBadge');
    if (data.status === 'ok') {
      badge.textContent = 'bridge ✓';
      badge.className = 'bridge-badge ok';
    } else {
      badge.textContent = 'bridge ✗';
      badge.className = 'bridge-badge down';
    }
  } catch(e) {
    const badge = document.getElementById('bridgeBadge');
    badge.textContent = 'bridge ✗';
    badge.className = 'bridge-badge down';
  }
}

function applyStatus(data) {
  const state = data.state || 'idle';
  const running = data.running || false;

  if (state === 'idle') setStatus('connected', 'Idle');
  else if (state === 'paused') setStatus('paused', 'Paused');
  else if (state === 'error') setStatus('error', 'Error');
  else if (running) setStatus('running', capitalize(state));
  else setStatus('connected', capitalize(state));

  document.getElementById('stepCount').textContent = data.step ? 'Step ' + data.step : '';
  document.getElementById('btnStart').disabled = running;
  document.getElementById('btnPause').disabled = !running || state === 'paused';
  document.getElementById('btnStop').disabled = !running;

  if (data.region) {
    document.getElementById('regionInfo').textContent = data.region;
  }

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

  if (data.last_analysis) {
    renderAnalysis(data.last_analysis);
  }

  if (data.log && data.log.length) {
    document.getElementById('logArea').textContent = data.log.join('\\n');
    const logEl = document.getElementById('logArea');
    logEl.scrollTop = logEl.scrollHeight;
  }
}

// ─── Window Focus ─────────────────────────────────────────────────

async function focusWindow() {
  const title = document.getElementById('focusTarget').value.trim();
  if (!title) {
    appendLog('Enter a window title to focus.');
    return;
  }
  const data = await api('POST', '/focus', { title });
  if (data.success) {
    appendLog('Focused: ' + title);
    pollActiveWindow();
  } else {
    appendLog('Focus failed: ' + (data.details || data.error || 'unknown'));
  }
}

// ─── Region ────────────────────────────────────────────────────────

async function selectRegion() {
  try {
    const resp = await api('POST', '/region/select');
    if (resp && resp.result === 'selector_launched') {
      appendLog('Region selector opened – drag to select. Right-click = full monitor. Esc = cancel.');
      pollForRegion();
      return;
    }
  } catch (e) {}
  vscode.postMessage({ type: 'select-region' });
  appendLog('Opening region selector…');
}

async function pollForRegion() {
  const start = Date.now();
  const poll = setInterval(async () => {
    if (Date.now() - start > 60000) { clearInterval(poll); return; }
    try {
      const st = await api('GET', '/status');
      if (st && st.region && st.region !== 'None') {
        clearInterval(poll);
        const m = st.region.match(/x=(\\d+).*?y=(\\d+).*?w=(\\d+).*?h=(\\d+)/);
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

async function scanTarget() {
  const target = document.getElementById('scanTarget').value.trim();
  appendLog('Scanning' + (target ? ' for ' + target : '') + '…');
  const data = await api('POST', '/scan', { target });
  if (data.analysis) {
    renderAnalysis(data.analysis);
    appendLog('Scan complete.');
    // Update region info from status
    const st = await api('GET', '/status');
    if (st && st.region) {
      document.getElementById('regionInfo').textContent = st.region;
    }
  } else {
    appendLog('Scan failed: ' + (data.error || 'unknown'));
  }
  refreshPreview();
}

window.addEventListener('message', (event) => {
  const msg = event.data;
  if (msg.type === 'region-selected' && msg.region) {
    const r = msg.region;
    document.getElementById('regLeft').value = r.left;
    document.getElementById('regTop').value = r.top;
    document.getElementById('regW').value = r.width;
    document.getElementById('regH').value = r.height;
    api('POST', '/region', r).then(data => {
      if (data.region) {
        document.getElementById('regionInfo').textContent = data.region;
        appendLog('Region selected & applied.');
      }
    });
  }
});

// ─── Auto Mode ────────────────────────────────────────────────────

async function runAutoMode() {
  const target = document.getElementById('autoTarget').value.trim();
  const goal = document.getElementById('autoGoal').value.trim();
  const maxSteps = parseInt(document.getElementById('autoSteps').value) || 5;
  const confidence = parseFloat(document.getElementById('autoConfidence').value) || 0.40;

  if (!goal) {
    appendLog('Please enter a goal for auto mode.');
    return;
  }

  autoRunning = true;
  document.getElementById('btnAutoRun').style.display = 'none';
  document.getElementById('btnAutoStop').style.display = 'block';
  const progress = document.getElementById('autoProgress');
  progress.classList.add('visible');
  document.getElementById('autoStepText').textContent = 'Starting…';
  document.getElementById('autoStatusText').textContent = '';
  appendLog('Auto mode: "' + goal + '" (max ' + maxSteps + ' steps)');

  try {
    const data = await api('POST', '/auto', {
      target,
      goal,
      max_steps: maxSteps,
      confidence_threshold: confidence,
      sync: true,
    });

    if (data.error) {
      appendLog('Auto mode error: ' + data.error);
    } else {
      const steps = data.steps_completed || data.steps || '?';
      appendLog('Auto mode complete: ' + steps + ' steps.');
      if (data.final_analysis) {
        renderAnalysis(data.final_analysis);
      } else if (data.history && data.history.length) {
        const last = data.history[data.history.length - 1];
        if (last.analysis) renderAnalysis(last.analysis);
      }
    }
  } catch(e) {
    appendLog('Auto mode failed: ' + e.message);
  } finally {
    autoRunning = false;
    document.getElementById('btnAutoRun').style.display = 'block';
    document.getElementById('btnAutoStop').style.display = 'none';
    progress.classList.remove('visible');
    refreshPreview();
  }
}

async function stopAutoMode() {
  await api('POST', '/stop');
  appendLog('Auto mode stopped.');
  autoRunning = false;
  document.getElementById('btnAutoRun').style.display = 'block';
  document.getElementById('btnAutoStop').style.display = 'none';
  document.getElementById('autoProgress').classList.remove('visible');
}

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
    html += '<h4>&#128065; Observation</h4><p>' + esc(a.observation) + '</p>';
  }
  if (a.diagnosis) {
    html += '<h4>&#128269; Diagnosis</h4><p>' + esc(a.diagnosis) + '</p>';
  }
  if (a.proposed_actions && a.proposed_actions.length) {
    html += '<h4>&#128736; Proposed Actions</h4>';
    a.proposed_actions.forEach((act, i) => {
      const actionType = act.action || 'unknown';
      const desc = act.description || '';
      const coords = formatCoords(act);
      html += '<div class="action-item">'
        + '<span class="action-num">' + (i + 1) + '</span>'
        + '<div class="action-body">'
        + '<span class="action-type">' + esc(actionType) + '</span>';
      if (desc) html += ' <span class="action-desc">' + esc(desc) + '</span>';
      if (coords) html += '<br/><span class="action-coords">' + esc(coords) + '</span>';
      html += '</div></div>';
    });
  }
  if (a.confidence != null) {
    const pct = (a.confidence * 100).toFixed(0);
    const color = a.confidence >= 0.7 ? 'var(--success)' : a.confidence >= 0.4 ? 'var(--warning)' : 'var(--error)';
    html += '<div class="confidence-container">'
      + '<span class="text-sm text-dim">Confidence</span>'
      + '<div class="confidence-bar-bg"><div class="confidence-bar-fill" style="width:' + pct + '%;background:' + color + ';"></div></div>'
      + '<span class="confidence-pct" style="color:' + color + ';">' + pct + '%</span>'
      + '</div>';
  }
  if (a.user_question) {
    html += '<h4>&#10067; AI Question</h4><p>' + esc(a.user_question) + '</p>';
  }

  card.innerHTML = html || '<p style="opacity:0.5;">No analysis yet. Use Single Capture or start the Agent.</p>';
}

function formatCoords(act) {
  const parts = [];
  if (act.x != null && act.y != null) parts.push('(' + act.x + ', ' + act.y + ')');
  if (act.start_x != null) parts.push('from (' + act.start_x + ',' + act.start_y + ') to (' + act.end_x + ',' + act.end_y + ')');
  if (act.key) parts.push('key=' + act.key);
  if (act.keys) parts.push('keys=' + act.keys.join('+'));
  if (act.text) parts.push('"' + (act.text.length > 30 ? act.text.substring(0, 30) + '…' : act.text) + '"');
  if (act.button && act.button !== 'left') parts.push('button=' + act.button);
  if (act.title) parts.push('title="' + act.title + '"');
  return parts.join('  ');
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

function clearLog() {
  document.getElementById('logArea').textContent = '';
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
    document.getElementById('activeWindowBar').style.display = 'flex';
    checkBridge();
    pollActiveWindow();
    appendLog('Auto-connected to server on port ' + port + '.');
  }
}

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
