"""FakeLLM：让抽取链路在没有真实 API key 的情况下可测。

用法::

    llm = FakeLLM(script=[bad_payload, good_payload])   # 第 1 次失败、第 2 次成功
    llm = FakeLLM(script=[LLMError("timeout")])         # 模拟模型/网络失败
"""

from __future__ import annotations

from typing import Any, Callable

from jobfit_api.llm.base import LLMError, LLMResponse

ScriptItem = dict[str, Any] | Exception | Callable[[dict[str, Any], int], dict[str, Any]]


class FakeLLM:
    model_name = "fake-deepseek-chat"

    def __init__(self, script: list[ScriptItem] | None = None) -> None:
        self.script: list[ScriptItem] = list(script or [])
        self.calls: list[dict[str, Any]] = []

    def complete_json(
        self,
        *,
        task: str,
        payload: dict[str, Any],
        attempt: int = 1,
    ) -> LLMResponse:
        self.calls.append({"task": task, "attempt": attempt, "payload": payload})
        if not self.script:
            raise AssertionError(
                f"FakeLLM 没有为 task={task} attempt={attempt} 配置响应"
            )
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            data = item(payload, attempt)
        else:
            data = item
        return LLMResponse(
            data=data,
            model=self.model_name,
            tokens_in=1200,
            tokens_out=340,
            latency_ms=7,
        )


__all__ = ["FakeLLM", "LLMError", "ScriptItem"]
