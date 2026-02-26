"""Allow running the package with ``python -m agent_viewer``.

This starts the HTTP control server, which can be driven from the
VS Code sidebar panel or any HTTP client.

Usage::

    python -m agent_viewer                  # defaults
    python -m agent_viewer --port 23120     # custom port
    python -m agent_viewer --config my.yaml # with config file
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

import yaml

from .server import AgentControlServer, DEFAULT_PORT


def _load_config(path: str | None) -> dict:
    cfg: dict = {}
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

    # Env-var overrides (use `or` instead of setdefault to handle empty strings)
    if os.environ.get("ANTHROPIC_API_KEY"):
        if not cfg.get("api_key"):
            cfg["api_key"] = os.environ["ANTHROPIC_API_KEY"]
    if os.environ.get("OPENAI_API_KEY"):
        if not cfg.get("openai_api_key"):
            cfg["openai_api_key"] = os.environ["OPENAI_API_KEY"]

    return cfg


def _load_system_prompt(cfg: dict) -> str:
    prompt = cfg.get("system_prompt", "")
    preset = cfg.get("preset", "")

    # If system_prompt looks like a preset name, resolve it
    if prompt and not preset:
        preset_path = os.path.join(os.path.dirname(__file__), "..", "presets", f"{prompt}.txt")
        if os.path.isfile(preset_path):
            with open(preset_path, "r", encoding="utf-8") as f:
                return f.read()

    # If explicit preset key is set, use that
    if preset and not prompt:
        preset_path = os.path.join(os.path.dirname(__file__), "..", "presets", f"{preset}.txt")
        if os.path.isfile(preset_path):
            with open(preset_path, "r", encoding="utf-8") as f:
                return f.read()

    return prompt


def main():
    parser = argparse.ArgumentParser(description="Agent Viewer – HTTP Control Server")
    parser.add_argument("-c", "--config", help="Path to YAML config file")
    parser.add_argument("-p", "--port", type=int, default=DEFAULT_PORT, help=f"Server port (default {DEFAULT_PORT})")
    parser.add_argument("--provider", choices=["anthropic", "openai", "vscode-lm"], help="AI provider")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,  # stdout so PowerShell doesn't treat logs as errors
    )

    cfg = _load_config(args.config)
    if args.provider:
        cfg["provider"] = args.provider

    prompt = _load_system_prompt(cfg)

    srv = AgentControlServer(config=cfg, system_prompt=prompt, port=args.port)
    print(f"Agent Viewer control server starting on port {args.port}…")
    srv.run_forever()


if __name__ == "__main__":
    main()
