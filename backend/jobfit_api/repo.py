"""租户隔离的唯一入口。

captain 决定：不使用 RLS，因此 ``owner_id`` 过滤必须在**每个查询**显式出现。
本模块是唯一的封装点：路由层不得直接 ``select(Model)`` 后忘记加 owner 条件。
"""

from __future__ import annotations

from typing import TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from jobfit_api.errors import not_found
from jobfit_api.models import Base

T = TypeVar("T", bound=Base)


def scoped(stmt: Select, model: type[T], owner_id: str) -> Select:
    """给查询加上 ``owner_id = 当前用户``（所有查询的唯一入口）。"""

    return stmt.where(model.owner_id == owner_id)


def select_owned(model: type[T], owner_id: str) -> Select:
    return scoped(select(model), model, owner_id)


def get_owned(
    session: Session,
    model: type[T],
    row_id: str,
    owner_id: str,
    *,
    message: str,
) -> T:
    """按 id 取行，越权/不存在都抛 ``404 NOT_FOUND``（不泄漏存在性）。"""

    row = (
        session.execute(select_owned(model, owner_id).where(model.id == row_id))
        .scalars()
        .first()
    )
    if row is None:
        raise not_found(message)
    return row


def count_owned(session: Session, model: type[T], owner_id: str) -> int:
    total = session.execute(
        scoped(select(func.count()).select_from(model), model, owner_id)
    ).scalar_one()
    return int(total)


def first_scoped(session: Session, stmt: Select):
    """执行一个**已经**用 ``scoped()/select_owned()`` 过滤过的查询，取第一行（无则 None）。"""

    return session.execute(stmt).scalars().first()


def count_scoped(session: Session, stmt: Select) -> int:
    """对**已经**过滤过的查询计数（分页 ``total`` 用）。"""

    total = session.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()
    return int(total)


def page_bounds(limit: int, offset: int) -> tuple[int, int]:
    return limit, offset
