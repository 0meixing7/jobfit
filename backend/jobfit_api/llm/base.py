"""LLM 抽象：抽取链路只依赖本协议，测试用 Fake 客户端即可（不需要真 key）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class LLMError(Exception):
    """模型/网络/额度失败。

    在抽取链路中会被转成 ``502 EXTRACTION_FAILED``（contract §2），
    绝不能返回假数据。
    """


@dataclass
class LLMResponse:
    data: dict[str, Any]
    model: str = ""
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int | None = None
    raw_text: str = ""


@runtime_checkable
class LLMClient(Protocol):
    """最小可用协议：给一份 payload，返回已解析的 JSON dict。"""

    model_name: str

    def complete_json(
        self,
        *,
        task: str,
        payload: dict[str, Any],
        attempt: int = 1,
    ) -> LLMResponse: ...


@dataclass
class LLMCallLog:
    """记录调用轨迹（测试断言重试次数用）。"""

    calls: list[dict[str, Any]] = field(default_factory=list)

    def record(self, task: str, attempt: int, payload: dict[str, Any]) -> None:
        self.calls.append({"task": task, "attempt": attempt, "payload": payload})
