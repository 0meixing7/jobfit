"""FastAPI 依赖：数据库会话 + 当前用户 + 请求 id。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from jobfit_api.auth import get_owner_id

__all__ = ["get_owner_id", "get_request_id", "get_session"]


def get_session(request: Request) -> Iterator[Session]:
    """每个请求一个 Session；异常一律回滚（已 commit 的部分保留）。"""

    factory = request.app.state.sessionmaker
    session: Session = factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_request_id(request: Request) -> str:
    """中间件写入的 X-Request-Id；同时也是 runs.id（契约 §1.6）。"""

    value = getattr(request.state, "request_id", None)
    if value:
        return str(value)
    fallback = str(uuid.uuid4())
    request.state.request_id = fallback
    return fallback
