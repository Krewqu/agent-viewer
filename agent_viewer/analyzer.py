"""AI analysis module – multi-provider support for screenshot analysis.

Supported providers:
  - anthropic  : Anthropic Claude (direct API)
  - openai     : OpenAI-compatible APIs (OpenAI, Azure OpenAI, LM Studio, Ollama, etc.)
  - vscode-lm  : VS Code Language Model API (uses your Copilot subscription)
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .capture import image_to_base64

logger = logging.getLogger(__name__)

# Maximum image dimension sent to the API to keep token usage reasonable.
DEFAULT_MAX_IMAGE_SIZE = (1920, 1080)

# Maximum conversation turns to keep (older ones are dropped to avoid
# unbounded context / cost growth).  Each "turn" = one user + one assistant msg.
MAX_CONVERSATION_TURNS = 10


@dataclass
class AnalysisResult:
    """Structured response from the AI analysis."""

    raw_text: str
    """Full text response from the model."""

    observation: str = ""
    """What the AI observes on screen."""

    diagnosis: str = ""
    """Identified issues / symptoms."""

    proposed_actions: List[Dict[str, Any]] = field(default_factory=list)
    """Machine-readable list of proposed actions.

    Each dict should contain at minimum:
        {"action": "<action_name>", ...kwargs}
    """

    confidence: float = 0.0
    """Self-reported confidence (0-1) that the proposed actions will resolve the issue."""

    needs_user_input: bool = False
    """Whether the AI wants to ask the user a question before acting."""

    user_question: str = ""
    """Question for the user, if any."""


# ═══════════════════════════════════════════════════════════════════════
# Abstract base
# ═══════════════════════════════════════════════════════════════════════


class BaseAnalyzer(ABC):
    """Abstract base for all AI analysis backends."""

    def __init__(
        self,
        system_prompt: str = "",
        max_tokens: int = 4096,
        max_image_size: tuple = DEFAULT_MAX_IMAGE_SIZE,
    ):
        self.system_prompt = system_prompt
        self.max_tokens = max_tokens
        self.max_image_size = max_image_size
        self.conversation: List[Dict[str, Any]] = []

    @abstractmethod
    def analyze_screenshot(
        self,
        image,
        user_message: str = "Analyze this screenshot.",
        extra_context: str = "",
    ) -> AnalysisResult:
        ...

    @abstractmethod
    def send_text(self, user_message: str) -> AnalysisResult:
        ...

    def reset_conversation(self) -> None:
        self.conversation.clear()

    def _trim_conversation(self) -> None:
        """Keep only the last MAX_CONVERSATION_TURNS user/assistant pairs.

        Old image-heavy messages are the main cost driver, so dropping
        them prevents unbounded context / token / cost growth.
        """
        max_msgs = MAX_CONVERSATION_TURNS * 2  # user + assistant per turn
        if len(self.conversation) > max_msgs:
            self.conversation = self.conversation[-max_msgs:]

    @staticmethod
    def parse_response(text: str) -> AnalysisResult:
        """Parse structured JSON from the model's response."""
        result = AnalysisResult(raw_text=text)
        json_str = _extract_json_block(text)
        if json_str:
            try:
                data = json.loads(json_str)
                result.observation = data.get("observation", "")
                result.diagnosis = data.get("diagnosis", "")
                result.proposed_actions = data.get("proposed_actions", [])
                result.confidence = float(data.get("confidence", 0))
                result.needs_user_input = data.get("needs_user_input", False)
                result.user_question = data.get("user_question", "")
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                logger.warning("Failed to parse JSON from model response: %s", exc)
        else:
            result.observation = text
        return result


# ═══════════════════════════════════════════════════════════════════════
# Provider 1: Anthropic
# ═══════════════════════════════════════════════════════════════════════


class AnthropicAnalyzer(BaseAnalyzer):
    """Anthropic Claude via the official SDK."""

    def __init__(
        self,
        api_key: str = "",
        model: str = "claude-sonnet-4-20250514",
        system_prompt: str = "",
        max_tokens: int = 4096,
        max_image_size: tuple = DEFAULT_MAX_IMAGE_SIZE,
    ):
        super().__init__(system_prompt, max_tokens, max_image_size)
        import anthropic
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def analyze_screenshot(self, image, user_message="Analyze this screenshot.", extra_context=""):
        b64 = image_to_base64(image, fmt="PNG", max_size=self.max_image_size)
        content: list = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
        ]
        text_parts = []
        if extra_context:
            text_parts.append(f"<context>\n{extra_context}\n</context>")
        text_parts.append(user_message)
        content.append({"type": "text", "text": "\n\n".join(text_parts)})

        self.conversation.append({"role": "user", "content": content})
        response = self._call_api()
        assistant_text = self._extract_text(response)
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def send_text(self, user_message: str):
        self.conversation.append({"role": "user", "content": user_message})
        response = self._call_api()
        assistant_text = self._extract_text(response)
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def _call_api(self):
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": self.conversation,
        }
        if self.system_prompt:
            kwargs["system"] = self.system_prompt
        logger.debug("Calling Anthropic API with %d messages", len(self.conversation))
        return self.client.messages.create(**kwargs)

    @staticmethod
    def _extract_text(response) -> str:
        return "\n".join(b.text for b in response.content if hasattr(b, "text"))


# ═══════════════════════════════════════════════════════════════════════
# Provider 2: OpenAI-compatible
# ═══════════════════════════════════════════════════════════════════════


class OpenAIAnalyzer(BaseAnalyzer):
    """OpenAI-compatible API (OpenAI, Azure OpenAI, LM Studio, Ollama, etc.)."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        model: str = "gpt-4o",
        system_prompt: str = "",
        max_tokens: int = 4096,
        max_image_size: tuple = DEFAULT_MAX_IMAGE_SIZE,
    ):
        super().__init__(system_prompt, max_tokens, max_image_size)
        from openai import OpenAI
        client_kwargs: Dict[str, Any] = {}
        if api_key:
            client_kwargs["api_key"] = api_key
        if base_url:
            client_kwargs["base_url"] = base_url
        self.client = OpenAI(**client_kwargs)
        self.model = model

    def analyze_screenshot(self, image, user_message="Analyze this screenshot.", extra_context=""):
        b64 = image_to_base64(image, fmt="PNG", max_size=self.max_image_size)
        content: list = [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]
        text_parts = []
        if extra_context:
            text_parts.append(f"<context>\n{extra_context}\n</context>")
        text_parts.append(user_message)
        content.append({"type": "text", "text": "\n\n".join(text_parts)})

        self.conversation.append({"role": "user", "content": content})
        assistant_text = self._call_api()
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def send_text(self, user_message: str):
        self.conversation.append({"role": "user", "content": user_message})
        assistant_text = self._call_api()
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def _call_api(self) -> str:
        messages = list(self.conversation)
        if self.system_prompt:
            messages = [{"role": "system", "content": self.system_prompt}] + messages
        logger.debug("Calling OpenAI-compatible API with %d messages", len(messages))
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
        )
        return response.choices[0].message.content or ""


# ═══════════════════════════════════════════════════════════════════════
# Provider 3: VS Code Language Model API  (Copilot)
# ═══════════════════════════════════════════════════════════════════════


class VSCodeLMAnalyzer(BaseAnalyzer):
    """Uses the VS Code Language Model API via a companion extension bridge.

    The companion VS Code extension exposes a local HTTP server that proxies
    requests through ``vscode.lm.selectChatModels()``.

    Default endpoint: http://127.0.0.1:23119/v1
    """

    def __init__(
        self,
        endpoint: str = "http://127.0.0.1:23119/v1",
        model: str = "",
        system_prompt: str = "",
        max_tokens: int = 4096,
        max_image_size: tuple = DEFAULT_MAX_IMAGE_SIZE,
        **_kwargs,
    ):
        super().__init__(system_prompt, max_tokens, max_image_size)
        self.endpoint = endpoint.rstrip("/")
        self.model = model

    def analyze_screenshot(self, image, user_message="Analyze this screenshot.", extra_context=""):
        b64 = image_to_base64(image, fmt="PNG", max_size=self.max_image_size)
        text_parts = []
        if extra_context:
            text_parts.append(f"<context>\n{extra_context}\n</context>")
        text_parts.append(user_message)

        payload = {
            "system_prompt": self.system_prompt,
            "messages": self.conversation + [
                {"role": "user", "content": [
                    {"type": "image_base64", "media_type": "image/png", "data": b64},
                    {"type": "text", "text": "\n\n".join(text_parts)},
                ]},
            ],
            "model": self.model,
            "max_tokens": self.max_tokens,
        }
        assistant_text = self._post(payload)
        self.conversation.append({"role": "user", "content": "\n\n".join(text_parts) + " [+ screenshot]"})
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def send_text(self, user_message: str):
        payload = {
            "system_prompt": self.system_prompt,
            "messages": self.conversation + [{"role": "user", "content": user_message}],
            "model": self.model,
            "max_tokens": self.max_tokens,
        }
        assistant_text = self._post(payload)
        self.conversation.append({"role": "user", "content": user_message})
        self.conversation.append({"role": "assistant", "content": assistant_text})
        self._trim_conversation()
        return self.parse_response(assistant_text)

    def _post(self, payload: dict) -> str:
        import urllib.request
        import urllib.error
        url = f"{self.endpoint}/analyze"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return body.get("text", body.get("content", ""))
        except urllib.error.URLError as exc:
            raise ConnectionError(
                f"Could not connect to VS Code LM bridge at {url}. "
                f"Make sure the Agent Viewer companion extension is running.\n"
                f"Error: {exc}"
            ) from exc


# ═══════════════════════════════════════════════════════════════════════
# Factory
# ═══════════════════════════════════════════════════════════════════════

PROVIDERS = {
    "anthropic": AnthropicAnalyzer,
    "openai": OpenAIAnalyzer,
    "vscode-lm": VSCodeLMAnalyzer,
}


def create_analyzer(provider: str, system_prompt: str = "", **kwargs) -> BaseAnalyzer:
    """Create an analyzer for the given provider.

    Parameters
    ----------
    provider : "anthropic", "openai", or "vscode-lm"
    system_prompt : system prompt text
    **kwargs : provider-specific args (api_key, model, base_url, endpoint, etc.)
    """
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider '{provider}'. Available: {', '.join(PROVIDERS.keys())}")
    cls = PROVIDERS[provider]
    return cls(system_prompt=system_prompt, **kwargs)


# Backward-compatible alias
Analyzer = AnthropicAnalyzer


def _extract_json_block(text: str) -> Optional[str]:
    """Extract the first ```json ... ``` fenced code block from *text*."""
    pattern = r"```json\s*\n?(.*?)\n?\s*```"
    match = re.search(pattern, text, re.DOTALL)
    if match:
        return match.group(1).strip()
    text_stripped = text.strip()
    if text_stripped.startswith("{") and text_stripped.endswith("}"):
        return text_stripped
    return None


# ---------------------------------------------------------------------------
# Default system prompts
# ---------------------------------------------------------------------------

DEFAULT_SYSTEM_PROMPT = """\
You are an AI screen-analysis agent.  The user will send you screenshots.

Your job:
1. OBSERVE: Describe what you see on screen – application, visible UI elements, any errors or anomalies.
2. DIAGNOSE: Identify any issues, errors, or things that look wrong.
3. PROPOSE: Suggest concrete actions to fix or investigate further.

ALWAYS respond with a JSON block inside ```json ... ``` fences with this schema:
{
  "observation": "what you see",
  "diagnosis": "identified issues",
  "proposed_actions": [
    {"action": "click", "x": 100, "y": 200, "description": "Click the OK button"},
    {"action": "type_text", "text": "hello", "description": "Type into the search box"}
  ],
  "confidence": 0.85,
  "needs_user_input": false,
  "user_question": ""
}

If you are unsure (<70% confidence) or need clarification, set needs_user_input=true and
put your question in user_question.  Keep proposed_actions empty in that case.

Available actions:
- move_to(x, y)
- click(x, y, button="left", clicks=1)
- double_click(x, y)
- right_click(x, y)
- drag_to(start_x, start_y, end_x, end_y)
- scroll(x, y, clicks)  [positive=up, negative=down]
- type_text(text)  — pastes via clipboard (Unicode-safe, fast, reliable)
- type_unicode(text)  — same as type_text (clipboard paste)
- press_key(key)  [e.g. "enter", "tab", "escape", "f5"]
- hotkey(key1, key2, ...)  [e.g. "ctrl", "s"]
- select_all_copy()
- paste()
- undo()
- wait(seconds)
- focus_window(title="window title substring")  — bring a window to the foreground by title

IMPORTANT WORKFLOW TIPS:
- Before typing or using hotkeys, ALWAYS make sure the correct window is focused.
  If unsure, use focus_window(title="...") first.
- After clicking, the focus may shift — verify before typing.
- Use focus_window before hotkey(ctrl, l) to ensure the address bar shortcut
  goes to the browser, not another application.

COORDINATE RULES (CRITICAL):
- All x/y values MUST be in IMAGE PIXEL SPACE — (0,0) is top-left of the image.
- The system automatically converts image coordinates to screen coordinates.
- Point at the EXACT CENTER of the target element (button text, icon, link text).
- For small buttons (< 30px wide in the image), be extra precise — a few pixels
  off can miss the target entirely.
- For text links, aim at the middle of the link text, not the edge.
- Double-check your coordinates against the image dimensions given in context.
- When in doubt, prefer clicking slightly INSIDE the element rather than on its edge.

Be precise with coordinates.  Check the extra context for exact image dimensions.
"""
