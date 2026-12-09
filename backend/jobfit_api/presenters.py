"""行 → 契约响应体（字段名/顺序严格对齐 docs/contracts.md）。

时间统一输出 ``YYYY-MM-DDTHH:MM:SSZ``（UTC，秒级）；分数为 JSON number。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from jobfit_api.models import ApplicationRow, JDRow, MatchRow, ResumeRow, RunRow


def iso_z(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _score(value: float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 1)


def jd_response(row: JDRow, *, deduped: bool = False) -> dict[str, Any]:
    """contract §3.3 的 201 响应体。"""

    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "company": row.company,
        "title": row.title,
        "location": row.location,
        "seniority": row.seniority,
        "employment_type": row.employment_type,
        "years_min": _score(row.years_min),
        "years_max": _score(row.years_max),
        "education_min": row.education_min,
        "source_url": row.source_url,
        "source_platform": row.source_platform,
        "content_hash": row.content_hash,
        "raw_text": row.raw_text,
        "extract_status": row.extract_status,
        "extract_error": row.extract_error,
        "extract_model": row.extract_model,
        "prompt_version": row.prompt_version,
        "extracted": row.extracted,
        "created_at": iso_z(row.created_at),
        "updated_at": iso_z(row.updated_at),
        "deduped": deduped,
    }


def match_response(
    row: MatchRow,
    *,
    rerun_of: str | None = None,
    latency_ms: int | None = None,
) -> dict[str, Any]:
    """contract §3.10 的 201 响应体。"""

    return {
        "id": row.id,
        "jd_id": row.jd_id,
        "resume_id": row.resume_id,
        "run_id": row.run_id,
        "rerun_of": rerun_of,
        "total_score": _score(row.total_score),
        "verdict": row.verdict,
        "subscores": row.subscores,
        "gaps": row.gaps or [],
        "evidence": row.evidence,
        "verification": row.verification,
        "rubric_version": row.rubric_version,
        "prompt_version": row.prompt_version,
        "model": row.model,
        "input_hash": row.input_hash,
        "latency_ms": latency_ms,
        "created_at": iso_z(row.created_at),
    }


def application_item(
    row: ApplicationRow,
    *,
    company: str | None,
    title: str | None,
    total_score: float | None,
) -> dict[str, Any]:
    """contract §3.15 item（列表项 / PATCH 响应体）。"""

    return {
        "id": row.id,
        "jd_id": row.jd_id,
        "resume_id": row.resume_id,
        "status": row.status,
        "channel": row.channel,
        "applied_at": iso_z(row.applied_at),
        "next_action_at": iso_z(row.next_action_at),
        "notes": row.notes,
        "jd": {"company": company, "title": title},
        "total_score": _score(total_score),
        "updated_at": iso_z(row.updated_at),
    }


def resume_list_item(row: ResumeRow) -> dict[str, Any]:
    """contract §3.9 列表项（8 字段，不含 skills/experiences 大字段）。"""

    skills = row.skills or []
    return {
        "id": row.id,
        "name": row.name,
        "years_experience": _score(row.years_experience),
        "highest_education": row.highest_education,
        "extract_status": row.extract_status,
        "is_default": bool(row.is_default),
        "skill_count": len(skills) if isinstance(skills, list) else 0,
        "created_at": iso_z(row.created_at),
    }


def resume_response(row: ResumeRow) -> dict[str, Any]:
    """contract §3.8 的 201 响应体去掉 ``deduped``（§3.9 详情复用同一结构）。"""

    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "name": row.name,
        "years_experience": _score(row.years_experience),
        "highest_education": row.highest_education,
        "skills": row.skills or [],
        "experiences": row.experiences or [],
        "extract_status": row.extract_status,
        "extract_error": row.extract_error,
        "is_default": bool(row.is_default),
        "created_at": iso_z(row.created_at),
        "updated_at": iso_z(row.updated_at),
    }


def application_created(
    row: ApplicationRow,
    *,
    company: str | None,
    title: str | None,
    total_score: float | None,
) -> dict[str, Any]:
    """contract §3.14 的 201 响应体（比列表项多 ``match_id`` 与 ``created_at``）。"""

    return {
        "id": row.id,
        "match_id": row.match_id,
        "jd_id": row.jd_id,
        "resume_id": row.resume_id,
        "status": row.status,
        "channel": row.channel,
        "applied_at": iso_z(row.applied_at),
        "next_action_at": iso_z(row.next_action_at),
        "notes": row.notes,
        "jd": {"company": company, "title": title},
        "total_score": _score(total_score),
        "created_at": iso_z(row.created_at),
        "updated_at": iso_z(row.updated_at),
    }


def jd_detail(row: JDRow) -> dict[str, Any]:
    """contract §3.5：单个 JD 完整对象 = §3.3 响应体去掉 ``deduped``。"""

    payload = jd_response(row)
    payload.pop("deduped", None)
    return payload


def jd_summary(row: JDRow) -> dict[str, Any]:
    """contract §3.4 列表项（含 t14 追加的 employment_type / years_max / education_min）。"""

    return {
        "id": row.id,
        "company": row.company,
        "title": row.title,
        "location": row.location,
        "seniority": row.seniority,
        "employment_type": row.employment_type,
        "years_min": _score(row.years_min),
        "years_max": _score(row.years_max),
        "education_min": row.education_min,
        "extract_status": row.extract_status,
        "source_platform": row.source_platform,
        "created_at": iso_z(row.created_at),
    }


def match_summary(row: MatchRow, *, rerun_of: str | None = None) -> dict[str, Any]:
    """contract §3.11 摘要（不带 evidence/gaps/verification；t14 追加 subscores/rerun_of）。"""

    return {
        "id": row.id,
        "jd_id": row.jd_id,
        "resume_id": row.resume_id,
        "run_id": row.run_id,
        "total_score": _score(row.total_score),
        "verdict": row.verdict,
        "subscores": row.subscores,
        "rubric_version": row.rubric_version,
        "created_at": iso_z(row.created_at),
        "rerun_of": rerun_of,
    }


def run_response(row: RunRow) -> dict[str, Any]:
    """contract §3.17（post-MVP 端点沿用同一结构，脚本/排查用）。"""

    return {
        "id": row.id,
        "purpose": row.purpose,
        "status": row.status,
        "model": row.model,
        "prompt_version": row.prompt_version,
        "rubric_version": row.rubric_version,
        "input_hash": row.input_hash,
        "attempt": row.attempt,
        "latency_ms": row.latency_ms,
        "tokens_in": row.tokens_in,
        "tokens_out": row.tokens_out,
        "cost_usd": row.cost_usd,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "created_at": iso_z(row.created_at),
        "finished_at": iso_z(row.finished_at),
    }
