"""JD 相关端点：POST /jds（导入）、GET /jds（列表）、GET /jds/{id}、POST /jds/{id}/extract。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from jobfit_api.config import JD_PROMPT_VERSION, PAGE_DEFAULT_LIMIT, PAGE_MAX_LIMIT
from jobfit_api.deps import get_owner_id, get_request_id, get_session
from jobfit_api.errors import validation_error
from jobfit_api.models import JDRow
from jobfit_api.presenters import jd_detail, jd_response, jd_summary
from jobfit_api.repo import count_scoped, get_owned, select_owned
from jobfit_api.schemas import (
    JDCreateRequest,
    JDDetail,
    JDExtractRequest,
    JDListResponse,
    JDResponse,
)
from jobfit_api.services.jd_import import extract_into_row, import_jd

router = APIRouter(tags=["jds"])


@router.post(
    "/jds",
    status_code=201,
    response_model=JDResponse,
    summary="导入 JD（存原文 + 同步结构化抽取）",
)
def post_jd(
    payload: JDCreateRequest,
    request: Request,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    result = import_jd(
        session,
        owner_id=owner_id,
        request_id=get_request_id(request),
        raw_text=payload.raw_text,
        source_url=payload.source_url,
        source_platform=payload.source_platform,
        company=payload.company,
        title=payload.title,
        extract=payload.extract,
        llm=request.app.state.llm,
    )
    return jd_response(result.row, deduped=result.deduped)


@router.get(
    "/jds",
    response_model=JDListResponse,
    summary="JD 列表（分页；可选 company / 关键词过滤）",
)
def list_jds(
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
    limit: int = Query(default=PAGE_DEFAULT_LIMIT, ge=1, le=PAGE_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    company: str | None = Query(default=None, max_length=120),
    q: str | None = Query(default=None, max_length=200),
) -> dict:
    # 不写裸 select：一律 repo.select_owned（owner_id 过滤的唯一入口）
    stmt = select_owned(JDRow, owner_id)
    if company and company.strip():
        stmt = stmt.where(JDRow.company.ilike(f"%{company.strip()}%"))
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(JDRow.title.ilike(needle), JDRow.raw_text.ilike(needle))
        )

    total = count_scoped(session, stmt)
    rows = (
        session.execute(
            stmt.order_by(JDRow.created_at.desc(), JDRow.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return {
        "items": [jd_summary(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/jds/{jd_id}",
    response_model=JDDetail,
    summary="JD 详情（contract §3.5：§3.3 响应体去掉 deduped）",
)
def get_jd(
    jd_id: str,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    row = get_owned(session, JDRow, jd_id, owner_id, message="JD 不存在或无权访问")
    return jd_detail(row)


@router.post(
    "/jds/{jd_id}/extract",
    response_model=JDDetail,
    summary="重新抽取（失败重试入口；force=false 且已成功时幂等返回）",
)
def reextract_jd(
    jd_id: str,
    request: Request,
    # 请求体可选：前端 reExtractJd 是不带 body 发的，缺省等价 {"force": false}
    payload: JDExtractRequest | None = Body(default=None),
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    row = get_owned(session, JDRow, jd_id, owner_id, message="JD 不存在或无权访问")
    body = payload or JDExtractRequest()

    if body.prompt_version != JD_PROMPT_VERSION:
        raise validation_error(
            f"不支持的 prompt_version：{body.prompt_version}",
            [
                {
                    "field": "prompt_version",
                    "issue": "unsupported_version",
                    "allowed": [JD_PROMPT_VERSION],
                }
            ],
        )

    # 幂等语义：已经成功抽出过、且没有强制重跑 → 直接返回既有结果，不重复烧模型额度
    if not body.force and row.extract_status == "succeeded" and row.extracted:
        return jd_detail(row)

    extract_into_row(
        session,
        row=row,
        owner_id=owner_id,
        request_id=get_request_id(request),
        llm=request.app.state.llm,
    )
    session.refresh(row)
    return jd_detail(row)
