"""Dev-only fault injection for the LLM (``XT_DEV_CHAOS=1``).

``ChaosLLMClient`` wraps a real client. When armed, the **next** call fails in the chosen
way and the mode disarms, so the UI can show a template fallback arriving within the
3 s budget. The 429 and 504 modes raise the same ``LLMUnavailable`` the Anthropic
client raises on those statuses. The timeout mode waits out the call's own timeout,
then raises ``timeout``.
"""

from __future__ import annotations

import threading
import time
from typing import Literal

from xtactician.generation.llm import LLMClient, LLMResult, LLMUnavailable

ChaosMode = Literal["429", "504", "timeout", "off"]


class ChaosLLMClient:
    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.model: str = inner.model
        self._mode: ChaosMode = "off"
        self._lock = threading.Lock()

    @property
    def mode(self) -> ChaosMode:
        return self._mode

    def arm(self, mode: ChaosMode) -> None:
        with self._lock:
            self._mode = mode

    def generate(self, system: str, user: str, *, timeout_s: float) -> LLMResult:
        with self._lock:
            mode, self._mode = self._mode, "off"
        if mode == "429":
            raise LLMUnavailable("rate_limited", "429 (chaos)")
        if mode == "504":
            raise LLMUnavailable("server_error", "504 (chaos)")
        if mode == "timeout":
            time.sleep(timeout_s)
            raise LLMUnavailable("timeout", f">{timeout_s:.1f}s (chaos)")
        return self.inner.generate(system, user, timeout_s=timeout_s)
