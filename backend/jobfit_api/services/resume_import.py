"""POST /resumes 编排：去重 → 落原文 → 抽取 → 回填列。

与 POST /jds 同一套错误语义（contract §3.8）：
  * 抽取失败时**原文已落库**（extract_status=failed / extract_error 可读）；
  * 失败码只有 422 EXTRACTION_INVALID_JSON / 502 EXTRACTION_FAILED，不返回 500；
  * 同用户同内容命中 (owner_id, content_hash) → 返回既有行并标记 deduped。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobfit_api.config import MAX_RAW_TEXT, MIN_RAW_TEXT
from jobfit_api.errors import ApiError, payload_too_large, validation_error
from jobfit_api.llm.base import LLMClient
from jobfit_api.models import ResumeRow, utcnow
from jobfit_api.normalize import content_hash, normalize_text
from jobfit_api.repo import scoped
from jobfit_api.services.extraction import (
    ExtractionInvalidJSON,
    ExtractionUnavailable,
    extract_resume,
)


@dataclass
class ResumeImportResult:
    row: ResumeRow
    deduped: bool


def import_resume(
    session: Session,
    *,
    owner_id: str,
    raw_text: str,
    name: str | None,
    extract: bool,
    llm: LLMClient,
) -> ResumeImportResult:
    if len(raw_text) > MAX_RAW_TEXT:
        raise payload_too_large(MAX_RAW_TEXT)

    normalized = normalize_text(raw_text)
    if len(normalized) < MIN_RAW_TEXT:
        raise validation_error(
            f"请求体校验失败：raw_text 不能少于 {MIN_RAW_TEXT} 字符",
            [{"field": "raw_text", "issue": f"must be at least {MIN_RAW_TEXT} characters"}],
        )

    digest = content_hash(normalized)
    existing = (
        session.execute(
            scoped(
                select(ResumeRow).where(ResumeRow.content_hash == digest),
                ResumeRow,
                owner_id,
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return ResumeImportResult(row=existing, deduped=True)

    row = ResumeRow(
        owner_id=owner_id,
        name=(name or "未命名简历"),
        file_path=None,
        raw_text=normalized,
        content_hash=digest,
        extract_status="pending",
        extract_error=None,
        is_default=False,
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    if not extract:
        return ResumeImportResult(row=row, deduped=False)

    try:
        result = extract_resume(llm, normalized)
    except ExtractionInvalidJSON as exc:
        row.extract_status = "failed"
        row.extract_error = (
            f"简历结构化抽取结果不满足 schema（已重试 {exc.attempts} 次）"
        )
        row.updated_at = utcnow()
        session.commit()
        raise ApiError(
            "EXTRACTION_INVALID_JSON",
            row.extract_error,
            details=[
                {
                    "field": f"extracted.{issue.get('field', '')}",
                    "issue": issue.get("issue", ""),
                    "resume_id": row.id,
                }
                for issue in exc.issues
            ],
        ) from exc
    except ExtractionUnavailable as exc:
        row.extract_status = "failed"
        row.extract_error = f"模型调用失败：{exc.message}"
        row.updated_at = utcnow()
        session.commit()
        raise ApiError(
            "EXTRACTION_FAILED",
            row.extract_error,
            details=[{"attempts": exc.attempts, "model": llm.model_name}],
        ) from exc

    data = result.extraction.model_dump(mode="json")
    row.name = (data.get("name") or row.name) or "未命名简历"
    row.years_experience = data.get("years_experience")
    row.highest_education = data.get("highest_education") or "unknown"
    row.skills = data.get("skills")
    row.experiences = data.get("experiences")
    row.extracted = data
    row.extract_status = "succeeded"
    row.extract_error = None
    row.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return ResumeImportResult(row=row, deduped=False)
