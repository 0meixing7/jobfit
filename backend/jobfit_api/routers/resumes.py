"""GET /resumes、GET /resumes/{id}（contract §3.9）。

前端 real 模式在导入页/匹配页必须先选到简历，否则匹配这一步发不出去
（docs/integration.md §4 的 P0 缺口）。MVP 没有 POST /resumes（post-MVP），
简历目前由 ``scripts/seed_demo.py`` 或数据层写入，这两个端点只读。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from jobfit_api.config import PAGE_DEFAULT_LIMIT, PAGE_MAX_LIMIT
from jobfit_api.deps import get_owner_id, get_session
from jobfit_api.models import ResumeRow
from jobfit_api.presenters import resume_list_item, resume_response
from jobfit_api.repo import count_scoped, get_owned, select_owned
from jobfit_api.schemas import ResumeCreateRequest, ResumeDetail, ResumeListResponse
from jobfit_api.services.resume_import import import_resume

router = APIRouter(tags=["resumes"])


@router.get(
    "/resumes",
    response_model=ResumeListResponse,
    summary="简历列表（前端选简历用）",
)
def list_resumes(
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
    limit: int = Query(default=PAGE_DEFAULT_LIMIT, ge=1, le=PAGE_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    is_default: bool | None = Query(default=None),
) -> dict:
    # 注意：这里不写裸 select，一律走 repo.select_owned（owner_id 过滤的唯一入口）
    stmt = select_owned(ResumeRow, owner_id)
    if is_default is not None:
        stmt = stmt.where(ResumeRow.is_default == is_default)

    total = count_scoped(session, stmt)
    rows = (
        session.execute(
            stmt.order_by(ResumeRow.created_at.desc(), ResumeRow.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return {
        "items": [resume_list_item(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/resumes/{resume_id}",
    response_model=ResumeDetail,
    summary="简历详情（含 skills / experiences，匹配页证据栏用）",
)
def get_resume(
    resume_id: str,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    # 跨用户/不存在一律 404，不泄漏存在性（contract §0 租户隔离）
    row = get_owned(
        session, ResumeRow, resume_id, owner_id, message="简历不存在或无权访问"
    )
    return resume_response(row)


@router.post(
    "/resumes",
    status_code=201,
    response_model=ResumeDetail,
    summary="导入简历（存原文 + 同步结构化抽取）",
)
def post_resume(
    payload: ResumeCreateRequest,
    request: Request,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    result = import_resume(
        session,
        owner_id=owner_id,
        raw_text=payload.raw_text,
        name=payload.name,
        extract=payload.extract,
        llm=request.app.state.llm,
    )
    return resume_response(result.row)
