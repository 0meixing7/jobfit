"""POST /matches — 对某 JD + 简历打分。contract §3.10。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from jobfit_api.config import (
    MATCH_PROMPT_VERSION,
    PAGE_DEFAULT_LIMIT,
    PAGE_MAX_LIMIT,
    RUBRIC_VERSION,
)
from jobfit_api.deps import get_owner_id, get_request_id, get_session
from jobfit_api.errors import validation_error
from jobfit_api.models import JDRow, MatchRow, ResumeRow, RunRow
from jobfit_api.presenters import match_response, match_summary
from jobfit_api.repo import count_scoped, first_scoped, get_owned, select_owned
from jobfit_api.schemas import (
    MatchCreateRequest,
    MatchListResponse,
    MatchResponse,
    MatchRerunRequest,
)
from jobfit_api.services.matching import create_match

router = APIRouter(tags=["matches"])


@router.post(
    "/matches",
    status_code=201,
    response_model=MatchResponse,
    summary="对某 JD + 简历打分（返回 5 个分项分与证据引用）",
)
def post_match(
    payload: MatchCreateRequest,
    request: Request,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    if payload.rubric_version != RUBRIC_VERSION:
        raise validation_error(
            f"不支持的 rubric_version：{payload.rubric_version}",
            [
                {
                    "field": "rubric_version",
                    "issue": "unsupported_version",
                    "allowed": [RUBRIC_VERSION],
                }
            ],
        )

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

    match, _run, rerun_of, latency_ms = create_match(
        session,
        owner_id=owner_id,
        request_id=get_request_id(request),
        jd=jd,
        resume=resume,
        strict_evidence=payload.strict_evidence,
        rubric_version=payload.rubric_version,
    )
    return match_response(match, rerun_of=rerun_of, latency_ms=latency_ms)


@router.get(
    "/matches/{match_id}",
    response_model=MatchResponse,
    summary="单次匹配详情（5 个分项 + 证据 + verification + rerun_of）",
)
def get_match(
    match_id: str,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    # 跨用户/不存在一律 404（contract §0）
    match = get_owned(
        session,
        MatchRow,
        match_id,
        owner_id,
        message="匹配记录不存在或无权访问",
    )

    # rerun_of 不落库（matches 表无该列），按 POST /matches 的同一口径重算：
    # 同 jd + 同 resume 里 created_at 更早的最新一条。
    previous = first_scoped(
        session,
        select_owned(MatchRow, owner_id)
        .where(
            MatchRow.jd_id == match.jd_id,
            MatchRow.resume_id == match.resume_id,
            MatchRow.id != match.id,
            MatchRow.created_at < match.created_at,
        )
        .order_by(MatchRow.created_at.desc()),
    )
    # latency_ms 挂在 runs 上（contract §3.17），详情页要展示就得按 run_id 取回。
    run = first_scoped(
        session, select_owned(RunRow, owner_id).where(RunRow.id == match.run_id)
    )
    return match_response(
        match,
        rerun_of=previous.id if previous is not None else None,
        latency_ms=run.latency_ms if run is not None else None,
    )


def _original_strict(session: Session, original: MatchRow) -> bool:
    """重跑继承原匹配的 strict_evidence（缺省 True）。

    首次匹配若以 strict_evidence=False 创建，重跑不能悄悄变严格——
    否则「重跑」会比原结果更容易 422，既不合理也让稳定性评测失真。
    """

    if not original.run_id:
        return True
    run = session.get(RunRow, original.run_id)
    if run is None or not isinstance(run.payload, dict):
        return True
    value = run.payload.get("strict_evidence")
    return True if value is None else bool(value)


def _rerun_of_map(
    session: Session, owner_id: str, rows: list[MatchRow]
) -> dict[str, str | None]:
    """给这一页的每条 match 算出 ``rerun_of``（同 jd+resume 中更早的最新一条）。

    只查一次：把本页涉及的 jd_id 一起取回（同一 owner），再在内存里按 created_at 倒序分组。
    """

    pairs = {(row.jd_id, row.resume_id) for row in rows}
    if not pairs:
        return {}

    candidates = (
        session.execute(
            select_owned(MatchRow, owner_id)
            .where(MatchRow.jd_id.in_({jd_id for jd_id, _resume in pairs}))
            .order_by(MatchRow.created_at.desc(), MatchRow.id.desc())
        )
        .scalars()
        .all()
    )

    grouped: dict[tuple[str, str], list[MatchRow]] = {}
    for candidate in candidates:
        key = (candidate.jd_id, candidate.resume_id)
        if key in pairs:
            grouped.setdefault(key, []).append(candidate)

    result: dict[str, str | None] = {}
    for group in grouped.values():
        for index, item in enumerate(group):
            result[item.id] = (
                group[index + 1].id if index + 1 < len(group) else None
            )
    return result


@router.get(
    "/matches",
    response_model=MatchListResponse,
    summary="匹配历史（摘要：不带 evidence/gaps/verification）",
)
def list_matches(
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
    limit: int = Query(default=PAGE_DEFAULT_LIMIT, ge=1, le=PAGE_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    jd_id: UUID | None = Query(default=None),
    resume_id: UUID | None = Query(default=None),
) -> dict:
    stmt = select_owned(MatchRow, owner_id)
    if jd_id is not None:
        stmt = stmt.where(MatchRow.jd_id == str(jd_id))
    if resume_id is not None:
        stmt = stmt.where(MatchRow.resume_id == str(resume_id))

    total = count_scoped(session, stmt)
    rows = (
        session.execute(
            stmt.order_by(MatchRow.created_at.desc(), MatchRow.id)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    rerun_map = _rerun_of_map(session, owner_id, list(rows))

    return {
        "items": [
            match_summary(row, rerun_of=rerun_map.get(row.id)) for row in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post(
    "/matches/{match_id}/rerun",
    status_code=201,
    response_model=MatchResponse,
    summary="同输入再跑一次（稳定性对比；rerun_of 指向被重跑的那条）",
)
def rerun_match(
    match_id: str,
    payload: MatchRerunRequest,
    request: Request,
    owner_id: str = Depends(get_owner_id),
    session: Session = Depends(get_session),
) -> dict:
    original = get_owned(
        session, MatchRow, match_id, owner_id, message="匹配记录不存在或无权访问"
    )

    if payload.rubric_version != RUBRIC_VERSION:
        raise validation_error(
            f"不支持的 rubric_version：{payload.rubric_version}",
            [
                {
                    "field": "rubric_version",
                    "issue": "unsupported_version",
                    "allowed": [RUBRIC_VERSION],
                }
            ],
        )

    jd = get_owned(
        session, JDRow, original.jd_id, owner_id, message="JD 不存在或无权访问"
    )
    resume = get_owned(
        session,
        ResumeRow,
        original.resume_id,
        owner_id,
        message="简历不存在或无权访问",
    )

    match, _run, _computed_rerun_of, latency_ms = create_match(
        session,
        owner_id=owner_id,
        request_id=get_request_id(request),
        jd=jd,
        resume=resume,
        strict_evidence=_original_strict(session, original),
        rubric_version=payload.rubric_version,
        prompt_version=payload.prompt_version or MATCH_PROMPT_VERSION,
        # 明确指向被重跑的那条（不能因为后来又有更新的 match 而漂移）
        rerun_of=original.id,
    )
    return match_response(
        match, rerun_of=original.id, latency_ms=latency_ms
    )
