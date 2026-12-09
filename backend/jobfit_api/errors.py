"""统一错误结构（contract §2）。

所有业务错误都必须抛 ``ApiError``，由 main.py 的 exception handler 渲染成
``{"error": {"code", "message", "details", "request_id"}}``。
禁止把可读错误做成 500（contract §2 末行）。
"""

from __future__ import annotations

from typing import Any

# 错误码 → HTTP 状态（contract §2 表）
ERROR_STATUS: dict[str, int] = {
    "VALIDATION_ERROR": 422,
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "INVALID_TRANSITION": 422,
    "EXTRACTION_INVALID_JSON": 422,
    "EXTRACTION_FAILED": 502,
    "EVIDENCE_UNVERIFIED": 422,
    "PAYLOAD_TOO_LARGE": 413,
    "RATE_LIMITED": 429,
    "INTERNAL_ERROR": 500,
}


class ApiError(Exception):
    """业务错误：携带契约错误码 + 可读 message + 结构化 details。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        if code not in ERROR_STATUS:
            raise ValueError(f"unknown error code: {code}")
        self.code = code
        self.message = message
        self.details: list[dict[str, Any]] = list(details or [])
        self.status_code = status_code or ERROR_STATUS[code]

    def payload(self, request_id: str) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
                "request_id": request_id,
            }
        }


# --- 便捷构造 ---------------------------------------------------------------

def not_found(message: str = "资源不存在或无权访问") -> ApiError:
    return ApiError("NOT_FOUND", message)


def validation_error(message: str, details: list[dict[str, Any]] | None = None) -> ApiError:
    return ApiError("VALIDATION_ERROR", message, details=details)


def conflict(message: str, details: list[dict[str, Any]] | None = None) -> ApiError:
    return ApiError("CONFLICT", message, details=details)


def invalid_transition(*, current: str, target: str, allowed: list[str]) -> ApiError:
    return ApiError(
        "INVALID_TRANSITION",
        f"不允许从 {current} 流转到 {target}",
        details=[{"from": current, "to": target, "allowed": allowed}],
    )


def payload_too_large(limit: int) -> ApiError:
    return ApiError(
        "PAYLOAD_TOO_LARGE",
        f"raw_text 超过 {limit} 字符上限，请截断后再提",
        details=[{"field": "raw_text", "issue": f"must be at most {limit} characters"}],
    )
