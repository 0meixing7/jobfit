"""MVP 鉴权：``AUTH_MODE=dev`` + ``X-Dev-User``。

captain 决定：不为 Supabase 登录卡主线；Bearer/JWT 校验标为 post-MVP，
本模块在非 dev 模式下**明确报错**而不是假装校验通过。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import Request

from jobfit_api.errors import ApiError, validation_error


def get_owner_id(request: Request) -> str:
    """FastAPI 依赖：返回当前用户的 ``owner_id``（UUID 字符串）。"""

    settings = request.app.state.settings
    if settings.auth_mode != "dev":
        raise ApiError(
            "UNAUTHORIZED",
            "MVP 仅支持 AUTH_MODE=dev；Bearer/Supabase 鉴权为 post-MVP（见 jobfit/backend/README.md）",
            details=[{"auth_mode": settings.auth_mode}],
        )
    raw = request.headers.get("X-Dev-User") or settings.dev_user_id
    try:
        return str(UUID(str(raw)))
    except (ValueError, AttributeError, TypeError) as exc:
        raise validation_error(
            "X-Dev-User 必须是 UUID 字符串",
            [{"field": "X-Dev-User", "issue": "invalid_uuid"}],
        ) from exc
