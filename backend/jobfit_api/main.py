"""FastAPI 应用装配。

  * 统一错误信封（contract §2）+ 请求头 X-Request-Id / X-Contract-Version（contract §0）
  * 会话/LLM 挂在 ``app.state`` 上，测试可注入 Fake 客户端与内存库（不需要真 key）
"""

from __future__ import annotations

import os
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from jobfit_api.config import APP_VERSION, CONTRACT_VERSION, Settings, get_settings
from jobfit_api.db import build_session_factory, create_all, init_engine
from jobfit_api.errors import ApiError
from jobfit_api.llm.base import LLMClient
from jobfit_api.llm.deepseek import build_llm
from jobfit_api.routers import applications, jds, matches, resumes

API_PREFIX = "/api/v1"

_HTTP_CODE_MAP = {
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "VALIDATION_ERROR",
}
_HTTP_MESSAGE_MAP = {
    404: "请求的路径或资源不存在（请检查 URL 与方法；契约清单见 README 的端点表）",
    405: "请求方法不被允许",
}


# 浏览器直连后端时的默认放行 origin（本地 dev）。部署时用 JOBFIT_CORS_ORIGINS 覆盖。
_DEFAULT_CORS_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000"


def _cors_origins() -> list[str]:
    raw = os.environ.get("JOBFIT_CORS_ORIGINS") or _DEFAULT_CORS_ORIGINS
    return [item.strip() for item in raw.split(",") if item.strip()]


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    if not value:
        value = str(uuid.uuid4())
        request.state.request_id = value
    return str(value)


def _json_error(status_code: int, error: ApiError, request: Request) -> JSONResponse:
    request_id = _request_id(request)
    return JSONResponse(
        status_code=status_code,
        content=error.payload(request_id),
        headers={
            "X-Request-Id": request_id,
            "X-Contract-Version": CONTRACT_VERSION,
        },
    )


def create_app(
    *,
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    engine: Engine | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    if engine is None:
        engine, sessionmaker = init_engine(
            settings.database_url, echo=settings.sql_echo
        )
    else:
        create_all(engine)
        sessionmaker = build_session_factory(engine)

    app = FastAPI(
        title="JobFit API",
        version=APP_VERSION,
        description=(
            "AI 岗位匹配与投递工作台后端。契约 contract-v1.0.0 / rubric-v1.1.0。\n\n"
            "已实现端点：POST /jds、GET /jds、GET /jds/{id}、POST /jds/{id}/extract、"
            "POST /matches、GET /matches、GET /matches/{id}、POST /matches/{id}/rerun、"
            "GET /resumes、GET /resumes/{id}、POST /resumes、GET /health、POST /applications、"
            "GET /applications、PATCH /applications/{id}"
        ),
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
    )

    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker
    app.state.llm = llm or build_llm(settings)

    @app.get(
        f"{API_PREFIX}/health",
        tags=["meta"],
        summary="健康检查（部署探活 / 评测前置检查）",
    )
    def health() -> dict:
        return {
            "status": "ok",
            "version": APP_VERSION,
            "contract_version": CONTRACT_VERSION,
        }

    # --- W4 集成（t5）：浏览器跨域 ---
    # 前端 NEXT_PUBLIC_API_MODE=real 时是浏览器直连 8000，没有 BFF 代理，
    # 不放行前端 origin 则三条主流程全部被 CORS 拦在 fetch 层。
    # 预检 OPTIONS 由 CORSMiddleware 直接应答，不进路由。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "X-Contract-Version"],
        max_age=600,
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        response.headers["X-Contract-Version"] = CONTRACT_VERSION
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _json_error(exc.status_code, exc, request)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details: list[dict[str, Any]] = []
        for error in exc.errors()[:20]:
            location = [
                str(part)
                for part in error.get("loc", ())
                if str(part) not in ("body", "query", "path", "header")
            ]
            details.append(
                {
                    "field": ".".join(location) or "body",
                    "issue": str(error.get("msg", "invalid")),
                }
            )
        first = details[0] if details else {"field": "body", "issue": "invalid"}
        api_error = ApiError(
            "VALIDATION_ERROR",
            f"请求体校验失败：{first['field']} {first['issue']}",
            details=details,
        )
        return _json_error(api_error.status_code, api_error, request)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code = _HTTP_CODE_MAP.get(exc.status_code, "INTERNAL_ERROR")
        message = _HTTP_MESSAGE_MAP.get(exc.status_code, str(exc.detail))
        api_error = ApiError(
            code,
            message,
            details=[{"path": request.url.path, "status": exc.status_code}],
            status_code=exc.status_code,
        )
        return _json_error(exc.status_code, api_error, request)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        api_error = ApiError(
            "INTERNAL_ERROR",
            "服务器内部错误，请凭 request_id 反馈",
            details=[{"type": exc.__class__.__name__}],
        )
        return _json_error(500, api_error, request)

    for router in (
        jds.router,
        matches.router,
        applications.router,
        resumes.router,
    ):
        app.include_router(router, prefix=API_PREFIX)

    return app
