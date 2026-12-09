"""DeepSeek（OpenAI 兼容）JSON 抽取客户端 + 无 key 时的降级客户端。

契约 §4.1: ``temperature=0``、``max_tokens=2000``、``response_format={"type":"json_object"}``。
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from jobfit_api.config import Settings
from jobfit_api.llm.base import LLMClient, LLMError, LLMResponse

SYSTEM_PROMPT = (
    "你是一个严格的信息抽取器。只输出 JSON 对象，不要任何解释或 markdown 代码块。"
    "所有 quote 必须从输入文本逐字复制，不得改写、不得编造。"
    "无法确定的字段填 null，数组没有内容填 []。"
)


class DeepSeekClient:
    """真实模型客户端（需要 ``JOBFIT_LLM_API_KEY`` / ``DEEPSEEK_API_KEY``）。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model_name = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport

    def complete_json(
        self,
        *,
        task: str,
        payload: dict[str, Any],
        attempt: int = 1,
    ) -> LLMResponse:
        body = {
            "model": self.model_name,
            "temperature": 0,
            "max_tokens": 2000,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {**payload, "attempt": attempt}, ensure_ascii=False
                    ),
                },
            ],
        }
        started = time.perf_counter()
        try:
            with httpx.Client(
                timeout=self._timeout_s, transport=self._transport
            ) as client:
                response = client.post(
                    f"{self._base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.HTTPError as exc:  # 网络/超时
            raise LLMError(f"模型调用失败：{exc.__class__.__name__}") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            raise LLMError(
                f"模型调用失败：HTTP {response.status_code} {response.text[:200]}"
            )
        try:
            envelope = response.json()
            content = envelope["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError("模型响应结构异常：缺少 choices[0].message.content") from exc
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"模型返回的不是合法 JSON：{content[:200]}") from exc
        if not isinstance(data, dict):
            raise LLMError("模型返回的 JSON 顶层不是对象")
        usage = envelope.get("usage") or {}
        return LLMResponse(
            data=data,
            model=self.model_name,
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            latency_ms=latency_ms,
            raw_text=content,
        )


class NullLLMClient:
    """无 key 时的客户端：一律抛 LLMError，保证「不返回假分数」。"""

    model_name = "unconfigured"

    def complete_json(
        self,
        *,
        task: str,
        payload: dict[str, Any],
        attempt: int = 1,
    ) -> LLMResponse:
        raise LLMError("no_api_key_configured：未配置 JOBFIT_LLM_API_KEY / DEEPSEEK_API_KEY")


def build_llm(settings: Settings) -> LLMClient:
    if not settings.llm_available:
        return NullLLMClient()
    return DeepSeekClient(
        api_key=settings.llm_api_key or "",
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        timeout_s=settings.llm_timeout_s,
    )
