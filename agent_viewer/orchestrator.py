"""Agent orchestrator – manages the observe → analyze → (confirm) → act loop."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from .analyzer import AnalysisResult, Analyzer
from .capture import Region, capture_region
from .controls import execute_action, ActionResult

try:
    from pyautogui import FailSafeException
except ImportError:
    FailSafeException = KeyboardInterrupt  # fallback

logger = logging.getLogger(__name__)


class AgentMode(str, Enum):
    """How the agent handles proposed actions."""

    STEP_BY_STEP = "step_by_step"
    """Pause after each analysis and wait for user approval."""

    CONTINUOUS = "continuous"
    """Execute approved actions automatically (still respects confidence threshold)."""


class AgentState(str, Enum):
    IDLE = "idle"
    OBSERVING = "observing"
    ANALYZING = "analyzing"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    WAITING_USER_INPUT = "waiting_user_input"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class StepRecord:
    """Record of a single observe→analyze→act cycle."""

    step_number: int
    timestamp: float
    analysis: Optional[AnalysisResult] = None
    approved_actions: List[Dict[str, Any]] = field(default_factory=list)
    action_results: List[ActionResult] = field(default_factory=list)
    user_response: str = ""
    error: str = ""


# Callback types
OnStateChange = Callable[[AgentState, Optional[str]], None]
OnStepComplete = Callable[[StepRecord], None]
OnApprovalNeeded = Callable[[AnalysisResult], None]
OnUserInputNeeded = Callable[[str], None]
OnLog = Callable[[str], None]


class AgentOrchestrator:
    """Core agent loop.

    Usage (step-by-step)::

        agent = AgentOrchestrator(analyzer, region, mode=AgentMode.STEP_BY_STEP)
        agent.on_approval_needed = my_approval_callback
        agent.on_user_input_needed = my_input_callback
        agent.start()             # begins observation
        # ... when approval callback fires, call:
        agent.approve_actions(approved_action_indices)
        # or
        agent.reject_actions("reason")

    Usage (continuous)::

        agent = AgentOrchestrator(analyzer, region, mode=AgentMode.CONTINUOUS)
        agent.start()  # runs until paused or error

    The orchestrator does NOT run its own thread – callers should drive it
    from a timer or event loop (e.g. Tkinter's `after()`).
    """

    def __init__(
        self,
        analyzer: Analyzer,
        region: Region,
        mode: AgentMode = AgentMode.STEP_BY_STEP,
        confidence_threshold: float = 0.70,
        loop_interval: float = 2.0,
        max_steps: int = 100,
    ):
        self.analyzer = analyzer
        self.region = region
        self.mode = mode
        self.confidence_threshold = confidence_threshold
        self.loop_interval = loop_interval  # seconds between cycles in continuous mode
        self.max_steps = max_steps

        self.state = AgentState.IDLE
        self.step_number = 0
        self.history: List[StepRecord] = []
        self._current_analysis: Optional[AnalysisResult] = None
        self._running = False
        self._consecutive_errors = 0
        self._max_consecutive_errors = 3  # stop after this many errors in a row

        # Callbacks (set by the UI layer)
        self.on_state_change: Optional[OnStateChange] = None
        self.on_step_complete: Optional[OnStepComplete] = None
        self.on_approval_needed: Optional[OnApprovalNeeded] = None
        self.on_user_input_needed: Optional[OnUserInputNeeded] = None
        self.on_log: Optional[OnLog] = None

    # -----------------------------------------------------------------
    # Public control
    # -----------------------------------------------------------------

    def start(self) -> None:
        """Begin the agent loop."""
        self._running = True
        self.step_number = 0
        self._consecutive_errors = 0
        self._set_state(AgentState.OBSERVING)
        self._log("Agent started.")

    def pause(self) -> None:
        self._running = False
        self._set_state(AgentState.PAUSED)
        self._log("Agent paused.")

    def resume(self) -> None:
        self._running = True
        self._set_state(AgentState.OBSERVING)
        self._log("Agent resumed.")

    def stop(self) -> None:
        self._running = False
        self._set_state(AgentState.IDLE)
        self._log("Agent stopped.")

    @property
    def is_running(self) -> bool:
        return self._running

    # -----------------------------------------------------------------
    # The main tick – should be called repeatedly from a timer
    # -----------------------------------------------------------------

    def tick(self) -> Optional[StepRecord]:
        """Perform one cycle of the agent loop.

        Returns a StepRecord when a full cycle completes, else None.
        This is non-blocking; call it from a UI timer.
        """
        if not self._running:
            return None

        if self.state in (AgentState.AWAITING_APPROVAL, AgentState.WAITING_USER_INPUT):
            # We're waiting for the user – don't do anything
            return None

        if self.state == AgentState.IDLE or self.state == AgentState.PAUSED:
            return None

        if self.step_number >= self.max_steps:
            self._log(f"Reached max steps ({self.max_steps}). Stopping.")
            self.stop()
            return None

        record = StepRecord(step_number=self.step_number, timestamp=time.time())

        try:
            # --- OBSERVE ---
            self._set_state(AgentState.OBSERVING)
            self._log(f"Step {self.step_number}: Capturing screen region…")
            image = capture_region(self.region)
            from .capture import _downscale
            _LM_MAX = (1280, 900)
            small = _downscale(image, _LM_MAX)
            sm_w, sm_h = small.size

            # --- ANALYZE ---
            self._set_state(AgentState.ANALYZING)
            self._log(f"Step {self.step_number}: Sending to AI for analysis…")
            region_ctx = (
                f"Image size: {sm_w}x{sm_h} pixels.\n"
                f"All x/y coordinates in proposed_actions MUST be in IMAGE PIXEL coordinates "
                f"(0,0 is top-left of the image, {sm_w-1},{sm_h-1} is bottom-right).\n"
                f"Point at the CENTER of buttons/controls."
            )
            analysis = self.analyzer.analyze_screenshot(
                small,
                user_message="Analyze this screenshot. Identify any issues and propose actions to resolve them.",
                extra_context=region_ctx,
            )
            # Convert image coords → absolute screen coords
            if analysis.proposed_actions:
                converted = []
                for act in analysis.proposed_actions:
                    act = dict(act)
                    if "x" in act and "y" in act:
                        ix, iy = float(act["x"]), float(act["y"])
                        act["x"] = int(self.region.left + ix * (self.region.width / sm_w))
                        act["y"] = int(self.region.top + iy * (self.region.height / sm_h))
                    for pfx in ("start_", "end_"):
                        xk, yk = f"{pfx}x", f"{pfx}y"
                        if xk in act and yk in act:
                            act[xk] = int(self.region.left + float(act[xk]) * (self.region.width / sm_w))
                            act[yk] = int(self.region.top + float(act[yk]) * (self.region.height / sm_h))
                    converted.append(act)
                analysis.proposed_actions = converted
            record.analysis = analysis
            self._current_analysis = analysis

            # --- NEEDS USER INPUT? ---
            if analysis.needs_user_input:
                self._set_state(AgentState.WAITING_USER_INPUT)
                self._log(f"AI asks: {analysis.user_question}")
                if self.on_user_input_needed:
                    self.on_user_input_needed(analysis.user_question)
                return None  # wait for user

            # --- CHECK CONFIDENCE ---
            if analysis.confidence < self.confidence_threshold:
                self._log(
                    f"Confidence {analysis.confidence:.0%} is below threshold "
                    f"{self.confidence_threshold:.0%}. Asking user."
                )
                self._set_state(AgentState.AWAITING_APPROVAL)
                if self.on_approval_needed:
                    self.on_approval_needed(analysis)
                return None

            # --- STEP-BY-STEP MODE: always ask ---
            if self.mode == AgentMode.STEP_BY_STEP:
                self._set_state(AgentState.AWAITING_APPROVAL)
                self._log("Step-by-step mode: awaiting user approval.")
                if self.on_approval_needed:
                    self.on_approval_needed(analysis)
                return None

            # --- CONTINUOUS MODE: auto-execute ---
            record = self._execute_actions(record, analysis.proposed_actions)

        except FailSafeException:
            # Mouse reached screen corner – hard-stop the agent
            record.error = "FAIL-SAFE triggered (mouse moved to screen corner)"
            self._log(f"\u26a0\ufe0f FAIL-SAFE: {record.error}")
            logger.warning("pyautogui fail-safe triggered – stopping agent")
            self.stop()
            self.history.append(record)
            if self.on_step_complete:
                self.on_step_complete(record)
            return record

        except Exception as exc:
            record.error = str(exc)
            self._set_state(AgentState.ERROR, str(exc))
            self._log(f"Error in step {self.step_number}: {exc}")
            logger.exception("Agent tick error")

            # Detect fatal (non-retryable) errors and stop immediately
            err_lower = str(exc).lower()
            _FATAL_KEYWORDS = [
                "authentication", "api_key", "auth_token",
                "unauthorized", "forbidden", "invalid api key",
                "could not resolve", "permission denied",
            ]
            is_fatal = any(kw in err_lower for kw in _FATAL_KEYWORDS)

            self._consecutive_errors += 1

            if is_fatal:
                self._log(f"Fatal error (authentication/config) – stopping agent.")
                self.stop()
            elif self._consecutive_errors >= self._max_consecutive_errors:
                self._log(
                    f"{self._consecutive_errors} consecutive errors – stopping agent. "
                    f"Fix the issue and restart."
                )
                self.stop()

        else:
            # Reset consecutive error counter on success
            self._consecutive_errors = 0

        self.history.append(record)
        self.step_number += 1

        if self.on_step_complete:
            self.on_step_complete(record)

        # In continuous mode, schedule next tick
        if self.mode == AgentMode.CONTINUOUS and self._running:
            self._set_state(AgentState.OBSERVING)

        return record

    # -----------------------------------------------------------------
    # User responses
    # -----------------------------------------------------------------

    def approve_actions(
        self,
        action_indices: Optional[List[int]] = None,
    ) -> Optional[StepRecord]:
        """User approves some or all proposed actions.

        Parameters
        ----------
        action_indices : list of indices into proposed_actions to execute.
                         None means approve ALL.
        """
        if self._current_analysis is None:
            return None

        actions = self._current_analysis.proposed_actions
        if action_indices is not None:
            actions = [actions[i] for i in action_indices if i < len(actions)]

        record = StepRecord(
            step_number=self.step_number,
            timestamp=time.time(),
            analysis=self._current_analysis,
        )
        record = self._execute_actions(record, actions)

        self.history.append(record)
        self.step_number += 1
        self._current_analysis = None

        if self.on_step_complete:
            self.on_step_complete(record)

        if self._running:
            self._set_state(AgentState.OBSERVING)

        return record

    def reject_actions(self, reason: str = "") -> None:
        """User rejects all proposed actions."""
        self._log(f"Actions rejected. {reason}")
        self._current_analysis = None
        if self._running:
            self._set_state(AgentState.OBSERVING)

    def provide_user_input(self, response: str) -> None:
        """User answers a question the AI asked."""
        self._log(f"User response: {response}")
        # Forward to AI as a follow-up message
        result = self.analyzer.send_text(response)
        self._current_analysis = result

        if result.needs_user_input:
            self._set_state(AgentState.WAITING_USER_INPUT)
            if self.on_user_input_needed:
                self.on_user_input_needed(result.user_question)
        elif self.mode == AgentMode.STEP_BY_STEP or result.confidence < self.confidence_threshold:
            self._set_state(AgentState.AWAITING_APPROVAL)
            if self.on_approval_needed:
                self.on_approval_needed(result)
        else:
            # Continuous + high confidence → auto-execute
            self.approve_actions()

    # -----------------------------------------------------------------
    # Internal
    # -----------------------------------------------------------------

    def _execute_actions(
        self,
        record: StepRecord,
        actions: List[Dict[str, Any]],
    ) -> StepRecord:
        """Execute a list of action dicts and update the record."""
        self._set_state(AgentState.EXECUTING)
        record.approved_actions = actions

        for action_dict in actions:
            action_name = action_dict.get("action", "")
            # Extract kwargs (everything except 'action' and 'description')
            kwargs = {k: v for k, v in action_dict.items() if k not in ("action", "description")}
            desc = action_dict.get("description", action_name)

            self._log(f"  Executing: {desc}")
            try:
                result = execute_action(action_name, **kwargs)
                record.action_results.append(result)
                self._log(f"    → {result.action}: {result.details}")
            except FailSafeException:
                # Re-raise so the tick() handler can stop the agent
                raise
            except Exception as exc:
                err_result = ActionResult(success=False, action=action_name, details=str(exc))
                record.action_results.append(err_result)
                self._log(f"    → FAILED: {exc}")

            # Small pause between actions for stability
            time.sleep(0.2)

        return record

    def _set_state(self, new_state: AgentState, detail: str = "") -> None:
        old = self.state
        self.state = new_state
        if old != new_state:
            logger.debug("State: %s -> %s %s", old, new_state, detail)
            if self.on_state_change:
                self.on_state_change(new_state, detail)

    def _log(self, message: str) -> None:
        logger.info(message)
        if self.on_log:
            self.on_log(message)
