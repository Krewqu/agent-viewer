"""Entry point for Agent Viewer."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import yaml


def load_config(config_path: str = "config.yaml") -> dict:
    """Load configuration from YAML file, falling back to defaults."""
    defaults = {
        "provider": "anthropic",
        "api_key": "",
        "model": "claude-sonnet-4-20250514",
        "openai_api_key": "",
        "openai_base_url": "",
        "vscode_lm_endpoint": "http://127.0.0.1:23119/v1",
        "mode": "step_by_step",
        "confidence_threshold": 0.70,
        "loop_interval": 2.0,
        "max_steps": 100,
        "max_image_width": 1920,
        "max_image_height": 1080,
        "system_prompt": "",
    }

    path = Path(config_path)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            file_cfg = yaml.safe_load(f) or {}
        defaults.update({k: v for k, v in file_cfg.items() if v is not None and v != ""})

    # Environment variable overrides for API keys
    env_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if env_key and not defaults["api_key"]:
        defaults["api_key"] = env_key

    env_openai = os.environ.get("OPENAI_API_KEY", "")
    if env_openai and not defaults["openai_api_key"]:
        defaults["openai_api_key"] = env_openai

    return defaults


def resolve_system_prompt(value: str) -> str:
    """Resolve system_prompt config value to actual prompt text.

    - Empty string → use built-in default (handled by Analyzer).
    - A preset name (e.g. "powerbi") → load from presets/ folder.
    - A file path → load from that file.
    """
    if not value:
        return ""

    # Check presets folder
    presets_dir = Path(__file__).resolve().parent.parent / "presets"
    preset_path = presets_dir / f"{value}.txt"
    if preset_path.exists():
        return preset_path.read_text(encoding="utf-8")

    # Check if it's a file path
    if Path(value).exists():
        return Path(value).read_text(encoding="utf-8")

    # Treat as inline prompt text
    return value


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="agent-viewer",
        description="Screen-capture + AI analysis + mouse/keyboard automation agent",
    )
    parser.add_argument(
        "-c", "--config",
        default="config.yaml",
        help="Path to config YAML file (default: config.yaml)",
    )
    parser.add_argument(
        "-k", "--api-key",
        default="",
        help="API key (Anthropic or OpenAI, depending on provider)",
    )
    parser.add_argument(
        "-m", "--model",
        default="",
        help="Model name (overrides config)",
    )
    parser.add_argument(
        "-p", "--preset",
        default="",
        help='System prompt preset name or file path (e.g. "powerbi")',
    )
    parser.add_argument(
        "--provider",
        default="",
        choices=["", "anthropic", "openai", "vscode-lm"],
        help='AI provider: "anthropic", "openai", or "vscode-lm"',
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Base URL for OpenAI-compatible API (e.g. http://localhost:1234/v1)",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    # Logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    # Load config
    cfg = load_config(args.config)

    # CLI overrides
    if args.api_key:
        cfg["api_key"] = args.api_key
    if args.model:
        cfg["model"] = args.model
    if args.preset:
        cfg["system_prompt"] = args.preset
    if args.provider:
        cfg["provider"] = args.provider
    if args.base_url:
        cfg["openai_base_url"] = args.base_url

    provider = cfg["provider"]

    # Validate that the chosen provider has the required keys
    if provider == "anthropic" and not cfg["api_key"]:
        print("ERROR: No Anthropic API key provided.", file=sys.stderr)
        print("  Set ANTHROPIC_API_KEY env var, or pass --api-key, or put it in config.yaml.", file=sys.stderr)
        sys.exit(1)
    if provider == "openai" and not cfg["openai_api_key"] and not cfg["api_key"]:
        # Allow --api-key to also work for OpenAI
        print("ERROR: No OpenAI API key provided.", file=sys.stderr)
        print("  Set OPENAI_API_KEY env var, or pass --api-key, or set openai_api_key in config.yaml.", file=sys.stderr)
        sys.exit(1)

    # Resolve system prompt
    system_prompt = resolve_system_prompt(cfg.get("system_prompt", ""))

    # Launch GUI
    from .ui import AgentViewerApp

    app = AgentViewerApp(config=cfg, system_prompt=system_prompt)
    app.run()


if __name__ == "__main__":
    main()
