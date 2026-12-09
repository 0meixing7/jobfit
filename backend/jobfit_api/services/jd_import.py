"""POST /jds 编排：去重 → 落原文 → 抽取（严格校验 + 重试 1 次）→ 回填列。

契约要点（docs/contracts.md §3.3）:
  * 抽取失败时**原文已落库**（extract_status=failed / extract_error 可读），
    错误响应 details[].jd_id 让客户端拿到该 JD；
  * 失败码只有两个：422 EXTRACTION_INVALID_JSON / 502 EXTRACTION_FAILED，不返回 500；
  * 同用户同内容命中 (owner_id, content_hash) → 返回既有行并置 deduped=true。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobfit_api.config import JD_PROMPT_VERSION, MAX_RAW_TEXT, MIN_RAW_TEXT
from jobfit_api.errors import ApiError, payload_too_large, validation_error
from jobfit_api.llm.base import LLMClient
from jobfit_api.models import JDRow, RunRow, utcnow
from jobfit_api.normalize import content_hash, normalize_text
from jobfit_api.repo import scoped
from jobfit_api.services.extraction import (
    ExtractionInvalidJSON,
    ExtractionUnavailable,
    JDExtractionResult,
    extract_jd,
)

# 校验错误码 → 中文说明（喂给人看的 extract_error / error.message）
_ISSUE_TEXT = {
    "quote_not_substring": "不是原文子串",
    "quote_empty": "为空",
    "placeholder_value": "是占位值",
}


@dataclass
class JDImportResult:
    row: JDRow
    deduped: bool


def _provisional_title(raw_text: str) -> str:
    for line in raw_text.split("\n"):
        stripped = line.strip()
        if stripped:
            return stripped[:160]
    return "未命名岗位"


def _describe_issues(issues: list[dict[str, str]]) -> str:
    if not issues:
        return "未知校验错误"
    first = issues[0]
    field = first.get("field", "")
    issue = first.get("issue", "")
    text = _ISSUE_TEXT.get(issue, issue)
    return f"{field} {text}".strip()


def _apply_extraction(
    row: JDRow, result: JDExtractionResult, payload_company: str | None, payload_title: str | None
) -> None:
    """把抽取结果映射到 jds 的可查询列；人工填写的值优先。"""

    extraction = result.extraction
    # 优先人工填写的值；其次抽取结果；最后保留库里已有的值（重新抽取时不要把已填的公司/标题洗掉）
    row.company = payload_company or extraction.company or row.company
    row.title = payload_title or extraction.title or row.title
    row.location = extraction.location
    row.seniority = extraction.seniority
    row.employment_type = extraction.employment_type
    row.years_min = extraction.years_min
    row.years_max = extraction.years_max
    row.education_min = extraction.education_min
    row.extracted = extraction.model_dump()
    row.extract_status = "succeeded"
    row.extract_error = None
    row.extract_model = result.model or None
    row.prompt_version = JD_PROMPT_VERSION
    row.updated_at = utcnow()


def import_jd(
    session: Session,
    *,
    owner_id: str,
    request_id: str,
    raw_text: str,
    source_url: str | None,
    source_platform: str | None,
    company: str | None,
    title: str | None,
    extract: bool,
    llm: LLMClient,
) -> JDImportResult:
    if len(raw_text) > MAX_RAW_TEXT:
        raise payload_too_large(MAX_RAW_TEXT)
    normalized = normalize_text(raw_text)
    if len(normalized) < MIN_RAW_TEXT:
        raise validation_error(
            f"请求体校验失败：raw_text 不能少于 {MIN_RAW_TEXT} 字符",
            [
                {
                    "field": "raw_text",
                    "issue": f"must be at least {MIN_RAW_TEXT} characters",
                }
            ],
        )
    if len(normalized) > MAX_RAW_TEXT:
        raise payload_too_large(MAX_RAW_TEXT)

    digest = content_hash(normalized)

    # 同用户同内容 → 幂等返回既有行（契约 §0）
    existing = (
        session.execute(
            scoped(select(JDRow).where(JDRow.content_hash == digest), JDRow, owner_id)
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return JDImportResult(row=existing, deduped=True)

    row = JDRow(
        owner_id=owner_id,
        company=company,
        title=title or _provisional_title(normalized),
        location=None,
        seniority="unknown",
        employment_type="unknown",
        years_min=None,
        years_max=None,
        education_min="unknown",
        raw_text=normalized,
        source_url=source_url,
        source_platform=source_platform,
        content_hash=digest,
        extract_status="pending",
        extract_error=None,
        extract_model=None,
        prompt_version=JD_PROMPT_VERSION,
        extracted=None,
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    if not extract:
        return JDImportResult(row=row, deduped=False)

    extract_into_row(
        session,
        row=row,
        owner_id=owner_id,
        request_id=request_id,
        llm=llm,
        company_override=company,
        title_override=title,
    )
    session.refresh(row)
    return JDImportResult(row=row, deduped=False)


def extract_into_row(
    session: Session,
    *,
    row: JDRow,
    owner_id: str,
    request_id: str,
    llm: LLMClient,
    company_override: str | None = None,
    title_override: str | None = None,
) -> JDExtractionResult:
    """对**已有** JD 行跑一次抽取（导入与「重新抽取」共用同一条链路）。

    成功 → 回填列 + runs.succeeded；失败 → ``extract_status=failed`` + 可读 ``extract_error``，
    并抛 ApiError（422 EXTRACTION_INVALID_JSON / 502 EXTRACTION_FAILED）——原文永远保留。
    """

    snapshot: dict[str, Any] = {
        "source_url": row.source_url,
        "source_platform": row.source_platform,
        "raw_text": row.raw_text[:2000],  # 脱敏快照，不落全量原文
        "raw_text_len": len(row.raw_text),
        "request_id": request_id,
    }
    run = RunRow(
        id=request_id,
        owner_id=owner_id,
        purpose="extract_jd",
        status="running",
        jd_id=row.id,
        resume_id=None,
        model=llm.model_name,
        prompt_version=JD_PROMPT_VERSION,
        rubric_version=None,
        input_hash=row.content_hash,
        attempt=1,
        payload=snapshot,
    )
    session.add(run)
    session.commit()

    try:
        result = extract_jd(llm, row.raw_text, source_url=row.source_url)
    except ExtractionInvalidJSON as exc:
        message = f"JD 结构化抽取结果不满足 schema（已重试 {exc.attempts - 1} 次）：{_describe_issues(exc.issues)}"
        row.extract_status = "failed"
        row.extract_error = message
        row.extract_model = llm.model_name
        row.updated_at = utcnow()
        run.status = "failed"
        run.error_code = "EXTRACTION_INVALID_JSON"
        run.error_message = message
        run.attempt = exc.attempts
        run.finished_at = utcnow()
        session.commit()
        raise ApiError(
            "EXTRACTION_INVALID_JSON",
            message,
            details=[
                {
                    "field": f"extracted.{issue.get('field', '')}",
                    "issue": issue.get("issue", ""),
                    "jd_id": row.id,
                }
                for issue in exc.issues
            ],
        ) from exc
    except ExtractionUnavailable as exc:
        message = f"模型调用失败：{exc.message}"
        row.extract_status = "failed"
        row.extract_error = message
        row.extract_model = llm.model_name
        row.updated_at = utcnow()
        run.status = "failed"
        run.error_code = "EXTRACTION_FAILED"
        run.error_message = message
        run.attempt = exc.attempts
        run.finished_at = utcnow()
        session.commit()
        raise ApiError(
            "EXTRACTION_FAILED",
            message,
            details=[{"attempts": exc.attempts, "model": llm.model_name}],
        ) from exc

    _apply_extraction(row, result, company_override, title_override)
    run.status = "succeeded"
    run.error_code = None
    run.error_message = None
    run.attempt = result.attempts
    run.latency_ms = result.latency_ms
    run.finished_at = utcnow()
    run.payload = {
        **snapshot,
        "warnings": result.warnings,
        "dropped_keywords": result.dropped_keywords,
        # t11：模型多返回的契约外字段（missing/reasoning/...）记录在这里，可审计
        "dropped_fields": result.dropped_fields,
        # t12：逐条容错记录（丢了哪些条目 / 哪些字段名被归一）
        "dropped_items": result.dropped_items,
        "aliased_items": result.aliased_items,
    }
    session.commit()
    session.refresh(row)
    return result
