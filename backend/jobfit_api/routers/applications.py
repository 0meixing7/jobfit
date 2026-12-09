"""GET /applications（看板列表）与 PATCH /applications/{id}（状态流转）。

契约: docs/contracts.md §3.15 / §3.16 + §1.7 状态机
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from jobfit_api.config import PAGE_DEFAULT_LIMIT, PAGE_MAX_LIMIT
from jobfit_api.deps import get_owner_id, get_session
from jobfit_api.errors import conflict, not_found, validation_error
from jobfit_api.models import (
    APPLICATION_STATUS_VALUES,
    ApplicationRow,
    JDRow,
    MatchRow,
    ResumeRow,
    utcnow,
)
from jobfit_api.presenters import application_created, application_item, iso_z
from jobfit_api.repo import first_scoped, get_owned, scoped, select_owned
from jobfit_api.schemas import (
    ApplicationCreated,
    ApplicationCreateRequest,
    ApplicationItem,
    ApplicationListResponse,
    ApplicationPatchRequest,
)
from jobfit_api.services.transitions import allowed_targets, assert_transition

router = APIRouter(tags=["applications"])

_ORDER_RE = re.compile(r"^(created_at|updated_at|next_action_at|applied_at)\.(asc|desc)$")
_ORDER_COLUMNS = {
    "created_at": ApplicationRow.created_at,
    "updated_at": ApplicationRow.updated_at,
    "next_action_at": ApplicationRow.next_action_at,
    "applied_at": ApplicationRow.applied_at,
}
_WRITABLE_FIELDS = {"status", "next_action_at", "notes"}


# ---------------------------------------------------------------------------
# 解析工具
# ---------------------------------------------------------------------------
def _parse_statuses(raw: str | None) -> list[str]:
    if not raw:
        return []
    values = [item.strip() for item in raw.split(",") if item.strip()]
    invalid = [value for value in values if value not in APPLICATION_STATUS_VALUES]
    if invalid:
        raise validation_error(
            f"status 取值非法：{'、'.join(invalid)}",
            [
                {
                    "field": "status",
                    "issue": "invalid_enum",
                    "allowed": list(APPLICATION_STATUS_VALUES),
                }
            ],
        )
    return values


def _parse_order(raw: str) -> tuple[str, str]:
    match = _ORDER_RE.match((raw or "").strip())
    if not match:
        raise validation_error(
            f"order 取值非法：{raw}",
            [
                {
                    "field": "order",
                    "issue": "must_match_field.direction",
                    "allowed": [
                        f"{field}.{direction}"
                        for field in _ORDER_COLUMNS
                        for direction in ("asc", "desc")
                    ],
                }
            ],
        )
    return match.group(1), match.group(2)


def _to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _to_utc_seconds(value: datetime | None) -> datetime | None:
    normalized = _to_utc(value)
    return normalized.replace(microsecond=0) if normalized else None


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------
def _select_records(
    session: Session,
    owner_id: str,
    *,
    conditions: Sequence[Any],
    order_expr: Any,
    limit: int,
    offset: int,
):
    stmt = (
        select(ApplicationRow, JDRow.company, JDRow.title, MatchRow.total_score)
        .select_from(ApplicationRow)
        .join(JDRow, JDRow.id == ApplicationRow.jd_id, isouter=True)
        .join(MatchRow, MatchRow.id == ApplicationRow.match_id, isouter=True)
    )
    if conditions:
        stmt = stmt.where(*conditions)
    stmt = (
        scoped(stmt, ApplicationRow, owner_id)
        .order_by(order_expr)
        .limit(limit)
        .offset(offset)
    )
    return session.execute(stmt).all()


def _count_records(
    session: Session, owner_id: str, *, conditions: Sequence[Any]
) -> int:
    base = select(ApplicationRow.id)
    if conditions:
        base = base.where(*conditions)
    base = scoped(base, ApplicationRow, owner_id)
    return int(
        session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    )


def _record_to_item(record: Any) -> dict[str, Any]:
    row, company, title, total_score = record
    return application_item(
        row, company=company, title=title, total_score=total_score
    )


def _counts_by_status(session: Session, owner_id: str) -> dict[str, int]:
    stmt = scoped(
        select(ApplicationRow.status, func.count()).group_by(ApplicationRow.status),
        ApplicationRow,
        owner_id,
    )
    counts = {status: 0 for status in APPLICATION_STATUS_VALUES}
    for status, total in session.execute(stmt).all():
        counts[str(status)] = int(total)
    return counts


# ---------------------------------------------------------------------------
# POST /applications —— 建投递卡（contract §3.14）
# ---------------------------------------------------------------------------
@router.post(
    "/applications",
    status_code=201,
    response_model=ApplicationCreated,
    summary="建投递卡（从匹配或直接建；同 JD+简历重复 → 409）",
)
def post_application(
    payload: ApplicationCreateRequest,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    # 引用的 JD/简历/匹配都必须属于当前用户，否则 404（不泄漏存在性）
    jd = get_owned(
        session, JDRow, str(payload.jd_id), owner_id, message="JD 不存在或无权访问"
    )
    resume = get_owned(
        session,
        ResumeRow,
        str(payload.resume_id),
        owner_id,
        message="简历不存在或无权访问",
    )
    jd_id, resume_id = jd.id, resume.id
    company, title = jd.company, jd.title

    match_id = str(payload.match_id) if payload.match_id is not None else None
    total_score = None
    if match_id is not None:
        match = get_owned(
            session,
            MatchRow,
            match_id,
            owner_id,
            message="匹配记录不存在或无权访问",
        )
        total_score = match.total_score

    # (owner_id, jd_id, resume_id) 唯一：先查再插，冲突按契约返回 409 + application_id
    existing = first_scoped(
        session,
        select_owned(ApplicationRow, owner_id).where(
            ApplicationRow.jd_id == jd_id,
            ApplicationRow.resume_id == resume_id,
        ),
    )
    if existing is not None:
        raise conflict(
            "该 JD + 简历已存在投递记录",
            [{"application_id": existing.id}],
        )

    row = ApplicationRow(
        owner_id=owner_id,
        match_id=match_id,
        jd_id=jd_id,
        resume_id=resume_id,
        status=payload.status,
        channel=payload.channel,
        # 直接以 applied/interview/offer 建卡时补 applied_at（schema 自检 7.2 要求）
        applied_at=(
            utcnow()
            if payload.status in {"applied", "interview", "offer"}
            else None
        ),
        next_action_at=None,
        notes=payload.notes,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:  # 并发下唯一约束兜底，绝不冒 500
        session.rollback()
        duplicate = first_scoped(
            session,
            select_owned(ApplicationRow, owner_id).where(
                ApplicationRow.jd_id == jd_id,
                ApplicationRow.resume_id == resume_id,
            ),
        )
        raise conflict(
            "该 JD + 简历已存在投递记录",
            [{"application_id": duplicate.id if duplicate is not None else None}],
        ) from exc

    session.refresh(row)
    return application_created(
        row, company=company, title=title, total_score=total_score
    )


# ---------------------------------------------------------------------------
# GET /applications
# ---------------------------------------------------------------------------
@router.get(
    "/applications",
    response_model=ApplicationListResponse,
    summary="投递看板列表（含 counts_by_status）",
)
def list_applications(
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
    status: str | None = Query(default=None, description="逗号分隔，如 interview,todo"),
    limit: int = Query(default=PAGE_DEFAULT_LIMIT, ge=1, le=PAGE_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    order: str = Query(default="updated_at.desc"),
) -> dict:
    statuses = _parse_statuses(status)
    field, direction = _parse_order(order)

    conditions: list[Any] = []
    if statuses:
        conditions.append(ApplicationRow.status.in_(statuses))

    column = _ORDER_COLUMNS[field]
    order_expr = column.asc() if direction == "asc" else column.desc()
    if field == "next_action_at":
        order_expr = order_expr.nulls_last()

    records = _select_records(
        session,
        owner_id,
        conditions=conditions,
        order_expr=order_expr,
        limit=limit,
        offset=offset,
    )
    total = _count_records(session, owner_id, conditions=conditions)

    return {
        "items": [_record_to_item(record) for record in records],
        "total": total,
        "limit": limit,
        "offset": offset,
        "counts_by_status": _counts_by_status(session, owner_id),
    }


# ---------------------------------------------------------------------------
# PATCH /applications/{application_id}
# ---------------------------------------------------------------------------
@router.patch(
    "/applications/{application_id}",
    response_model=ApplicationItem,
    summary="投递状态流转 / 备注（非法流转 422 INVALID_TRANSITION）",
)
def patch_application(
    application_id: str,
    payload: ApplicationPatchRequest,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    if not (_WRITABLE_FIELDS & payload.model_fields_set):
        raise validation_error(
            "至少需要提供 status / next_action_at / notes 之一",
            [{"field": "body", "issue": "at_least_one_field_required"}],
        )

    row = get_owned(
        session,
        ApplicationRow,
        application_id,
        owner_id,
        message="投递记录不存在或无权访问",
    )

    # 并发保护（契约 §3.16）
    if payload.expected_updated_at is not None:
        expected = _to_utc_seconds(payload.expected_updated_at)
        actual = _to_utc_seconds(row.updated_at)
        if expected != actual:
            raise conflict(
                "投递记录已被修改，请刷新后重试",
                [
                    {
                        "expected_updated_at": iso_z(expected),
                        "updated_at": iso_z(actual),
                    }
                ],
            )

    if "status" in payload.model_fields_set and payload.status is not None:
        assert_transition(row.status, payload.status)
        if payload.status == "applied" and row.applied_at is None:
            row.applied_at = utcnow()  # 首次转 applied 自动写入（契约 §3.16）
        row.status = payload.status

    if "next_action_at" in payload.model_fields_set:
        row.next_action_at = _to_utc(payload.next_action_at)
    if "notes" in payload.model_fields_set:
        row.notes = payload.notes

    row.updated_at = utcnow()
    session.commit()
    session.refresh(row)

    records = _select_records(
        session,
        owner_id,
        conditions=[ApplicationRow.id == row.id],
        order_expr=ApplicationRow.updated_at.desc(),
        limit=1,
        offset=0,
    )
    if not records:
        raise not_found("投递记录不存在或无权访问")
    return _record_to_item(records[0])


# 供路由/文档引用（PATCH 非法流转时 details.allowed 的来源）
__all__ = ["router", "allowed_targets"]
