# VS Code LM Bridge Extension

This is a companion VS Code extension for Agent Viewer.  It exposes a local HTTP server that proxies requests from the Agent Viewer Python tool to the VS Code Language Model API, allowing you to use your **GitHub Copilot subscription** as the AI backend.

## Setup

1. Open this folder in VS Code:
   ```
   code vscode-extension
   ```

2. Press **F5** to launch the Extension Development Host, OR:

3. Package and install permanently:
   ```bash
   npm install -g @vscode/vsce
   cd vscode-extension
   vsce package
   code --install-extension agent-viewer-bridge-0.2.0.vsix
   ```

## Usage

- The bridge starts automatically when VS Code opens (configurable via `agentViewerBridge.autoStart`)
- Default port: **23119**
- Health check: `GET http://127.0.0.1:23119/v1/health`
- Available models: `GET http://127.0.0.1:23119/v1/models`

In Agent Viewer, select **vscode-lm** as the provider (or set `provider: "vscode-lm"` in config.yaml).

## Commands

- **Agent Viewer: Start Copilot Bridge** – manually start the server
- **Agent Viewer: Stop Copilot Bridge** – stop the server

## Limitations

- The VS Code Language Model API may not support direct image/vision input yet. The extension passes screenshot context as text descriptions. For full vision support, use the `anthropic` or `openai` providers.
- The bridge only works when VS Code is running with this extension active.
