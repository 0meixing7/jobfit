"""POST /matches 编排：规则引擎评分 → 证据校验 → 落库（+ runs 可观测）。

契约要点（docs/contracts.md §3.10 / §5 / rubric §4.3）:
  * 5 个分项 + 每条证据（jd_quote / resume_quote / span / verified）；
  * **落库边界二次校验**：score_match 之后必过 ``reverify_result``，引文一律重新
    按 raw_text 校验，``verified`` 标记由这一次计算决定（上游无法伪造）；
  * strict_evidence=true 且某分项无通过校验的证据 → 422 EVIDENCE_UNVERIFIED，不落库；
  * 同一 jd+resume 允许重复评分（重跑语义），响应附 rerun_of；
  * run.id = 响应头 X-Request-Id（契约 §1.6）。
"""

from __future__ import annotations

import time

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from jobfit_api.config import MATCH_PROMPT_VERSION, RUBRIC_VERSION
from jobfit_api.errors import ApiError
from jobfit_api.extract_schemas import JDExtractionStored, ResumeExtraction
from jobfit_api.models import JDRow, MatchRow, ResumeRow, RunRow, utcnow
from jobfit_api.repo import scoped
from jobfit_api.services.scoring import (
    ScoreResult,
    enforce_evidence,
    input_hash,
    reverify_result,
    score_match,
)

# 评分器版本（规则引擎，不是模型）：写进 matches.model，便于回溯口径
SCORER_MODEL = "jobfit-rule-engine-v1"


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _load_extraction(row: JDRow | ResumeRow, kind: str):
    try:
        if kind == "jd":
            return JDExtractionStored.model_validate(row.extracted)
        return ResumeExtraction.model_validate(row.extracted)
    except ValidationError as exc:
        raise ApiError(
            "EXTRACTION_FAILED",
            f"{'JD' if kind == 'jd' else '简历'}抽取结果结构不可用，请重新抽取",
            details=[{"reason": "stored_extraction_invalid", "errors": len(exc.errors())}],
        ) from exc


def create_match(
    session: Session,
    *,
    owner_id: str,
    request_id: str,
    jd: JDRow,
    resume: ResumeRow,
    strict_evidence: bool,
    rubric_version: str = RUBRIC_VERSION,
    prompt_version: str = MATCH_PROMPT_VERSION,
    model: str = SCORER_MODEL,
    rerun_of: str | None = None,
) -> tuple[MatchRow, RunRow, str | None, int]:
    """返回 (match 行, run 行, rerun_of, latency_ms)。

    ``rerun_of`` 显式给定时用它（POST /matches/{id}/rerun 要求"指向被重跑的那条"），
    否则按"同 jd+resume 里更早的最新一条"推断。
    """

    if jd.extract_status != "succeeded" or not jd.extracted:
        # 契约 §3.2：拿不到可靠输入时返回 502，不返回假分数
        raise ApiError(
            "EXTRACTION_FAILED",
            "JD 尚未成功抽取，无法评分（请先以 extract=true 导入或重新抽取）",
            details=[{"jd_id": jd.id, "extract_status": jd.extract_status}],
        )
    if resume.extract_status != "succeeded" or not resume.extracted:
        raise ApiError(
            "EXTRACTION_FAILED",
            "简历尚未成功抽取，无法评分",
            details=[{"resume_id": resume.id, "extract_status": resume.extract_status}],
        )

    jd_extraction: JDExtractionStored = _load_extraction(jd, "jd")
    resume_extraction: ResumeExtraction = _load_extraction(resume, "resume")

    if rerun_of is None:
        previous = (
            session.execute(
                scoped(
                    select(MatchRow)
                    .where(MatchRow.jd_id == jd.id, MatchRow.resume_id == resume.id)
                    .order_by(MatchRow.created_at.desc()),
                    MatchRow,
                    owner_id,
                )
            )
            .scalars()
            .first()
        )
        rerun_of = previous.id if previous is not None else None

    digest = input_hash(
        owner_id, jd.content_hash, resume.content_hash, rubric_version, prompt_version
    )
    started = time.perf_counter()
    run = RunRow(
        id=request_id,
        owner_id=owner_id,
        purpose="match",
        status="running",
        jd_id=jd.id,
        resume_id=resume.id,
        model=model,
        prompt_version=prompt_version,
        rubric_version=rubric_version,
        input_hash=digest,
        attempt=1,
        payload={
            "jd_id": jd.id,
            "resume_id": resume.id,
            "strict_evidence": strict_evidence,
            "rerun_of": rerun_of,
        },
    )
    session.add(run)
    session.commit()

    try:
        result: ScoreResult = score_match(
            jd_extraction, jd.raw_text, resume_extraction, resume.raw_text
        )
        # 落库前的最后一道闸：不信任 score_match 给出的 verified/verification，
        # 用两侧 raw_text 把全部引文重新校验一遍（NFC 归一 + 逐字子串 + span 一致）。
        result = reverify_result(result, jd.raw_text, resume.raw_text)
        if result.dropped_items:
            # 引擎主动丢弃的命中（如 bonus 命中但取不到逐字引文）记进 runs.payload
            run.payload = {
                **(run.payload or {}),
                "dropped_items": result.dropped_items,
            }
        result = enforce_evidence(result, strict=strict_evidence)
    except ApiError as exc:
        run.status = "failed"
        run.error_code = exc.code
        run.error_message = exc.message
        run.latency_ms = _elapsed_ms(started)
        run.finished_at = utcnow()
        session.commit()
        raise
    except Exception as exc:  # 未预期异常：记录后交给全局兜底（500 INTERNAL_ERROR）
        run.status = "failed"
        run.error_code = "INTERNAL_ERROR"
        run.error_message = exc.__class__.__name__
        run.latency_ms = _elapsed_ms(started)
        run.finished_at = utcnow()
        session.commit()
        raise

    latency_ms = _elapsed_ms(started)
    match = MatchRow(
        owner_id=owner_id,
        jd_id=jd.id,
        resume_id=resume.id,
        run_id=run.id,
        total_score=result.total_score,
        verdict=result.verdict,
        subscores=result.subscores,
        evidence=result.evidence,
        gaps=result.gaps,
        verification=result.verification,
        rubric_version=rubric_version,
        prompt_version=prompt_version,
        model=model,
        input_hash=digest,
        created_at=utcnow(),
    )
    session.add(match)
    run.status = "succeeded"
    run.latency_ms = latency_ms
    run.finished_at = utcnow()
    session.commit()
    session.refresh(match)
    return match, run, rerun_of, latency_ms
