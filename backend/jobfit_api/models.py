"""数据层模型（SQLAlchemy 2.0 声明式）。

方言决策（captain 2026-12-08）:
  * 运行时 DDL 以本文件的模型为准，开发环境 SQLite；``db/schema.sql`` 仅作 Postgres 参考。
  * JSON 字段统一用 SQLAlchemy ``JSON``（SQLite/Postgres 都兼容），不用 JSONB。
  * 主键 ``String(36)`` + 应用层 ``uuid4()``，不依赖 ``gen_random_uuid()``。
  * 不用触发器：``updated_at`` 由 ORM 的 ``onupdate`` 在应用层维护。
  * 不用 RLS：``owner_id`` 过滤集中在 ``jobfit_api.repo``（见 ``scoped``）。

表结构与 jobfit/db/schema.sql / docs/contracts.md §1 一一对应。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """UTC 当前时间（带时区，微秒保留用于排序；对外输出截到秒）。"""

    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


SENIORITY_VALUES = ("intern", "junior", "mid", "senior", "staff", "unknown")
EMPLOYMENT_VALUES = ("full_time", "part_time", "intern", "contract", "unknown")
EDUCATION_VALUES = ("none", "associate", "bachelor", "master", "phd", "unknown")
EXTRACT_STATUS_VALUES = ("pending", "succeeded", "failed")
VERDICT_VALUES = ("match", "partial", "mismatch")
APPLICATION_STATUS_VALUES = (
    "todo",
    "applied",
    "interview",
    "offer",
    "rejected",
    "ghosted",
)
RUN_PURPOSE_VALUES = ("extract_jd", "extract_resume", "match")
RUN_STATUS_VALUES = ("running", "succeeded", "failed")


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    joined = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} in ({joined})", name=name)


# ---------------------------------------------------------------------------
# 1. jds — 岗位
# ---------------------------------------------------------------------------
class JDRow(Base):
    __tablename__ = "jds"
    __table_args__ = (
        CheckConstraint("length(title) between 1 and 160", name="jds_title_len"),
        CheckConstraint(
            "company is null or length(company) <= 120", name="jds_company_len"
        ),
        CheckConstraint(
            "location is null or length(location) <= 120", name="jds_location_len"
        ),
        CheckConstraint(
            "source_platform is null or length(source_platform) <= 80",
            name="jds_source_platform_len",
        ),
        CheckConstraint(
            "length(raw_text) between 40 and 20000", name="jds_raw_text_len"
        ),
        CheckConstraint(
            "content_hash like 'sha256:%'", name="jds_content_hash_fmt"
        ),
        _in_check("seniority", SENIORITY_VALUES, "jds_seniority_enum"),
        _in_check("employment_type", EMPLOYMENT_VALUES, "jds_employment_enum"),
        _in_check("education_min", EDUCATION_VALUES, "jds_education_enum"),
        _in_check("extract_status", EXTRACT_STATUS_VALUES, "jds_extract_status_enum"),
        CheckConstraint(
            "years_min is null or (years_min >= 0 and years_min <= 40)",
            name="jds_years_min_range",
        ),
        CheckConstraint(
            "years_max is null or (years_max >= 0 and years_max <= 40)",
            name="jds_years_max_range",
        ),
        CheckConstraint(
            "years_min is null or years_max is null or years_max >= years_min",
            name="jds_years_order",
        ),
        UniqueConstraint("owner_id", "content_hash", name="jds_owner_content_hash_uniq"),
        Index("jds_owner_created_idx", "owner_id", "created_at"),
        Index("jds_owner_status_idx", "owner_id", "extract_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)

    company: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    seniority: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )
    employment_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )
    years_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    years_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    education_min: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )

    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_platform: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)

    extract_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default="pending"
    )
    extract_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    extract_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="jd-extract-v1.0.0"
    )
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------------------
# 2. resumes — 简历（MVP 无导入端点，由种子脚本 / 测试 fixture 写入）
# ---------------------------------------------------------------------------
class ResumeRow(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint("length(name) between 1 and 120", name="resumes_name_len"),
        CheckConstraint(
            "length(raw_text) between 40 and 20000", name="resumes_raw_text_len"
        ),
        CheckConstraint("content_hash like 'sha256:%'", name="resumes_content_hash_fmt"),
        CheckConstraint(
            "years_experience is null or (years_experience >= 0 and years_experience <= 50)",
            name="resumes_years_range",
        ),
        _in_check("highest_education", EDUCATION_VALUES, "resumes_education_enum"),
        _in_check(
            "extract_status", EXTRACT_STATUS_VALUES, "resumes_extract_status_enum"
        ),
        UniqueConstraint(
            "owner_id", "content_hash", name="resumes_owner_content_hash_uniq"
        ),
        Index("resumes_owner_created_idx", "owner_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)

    name: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)

    years_experience: Mapped[float | None] = mapped_column(Float, nullable=True)
    highest_education: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )
    skills: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    experiences: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True
    )
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    extract_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default="pending"
    )
    extract_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------------------
# 3. runs — 每次模型调用一条，id 同时是 X-Request-Id
# ---------------------------------------------------------------------------
class RunRow(Base):
    __tablename__ = "runs"
    __table_args__ = (
        _in_check("purpose", RUN_PURPOSE_VALUES, "runs_purpose_enum"),
        _in_check("status", RUN_STATUS_VALUES, "runs_status_enum"),
        CheckConstraint("attempt >= 1", name="runs_attempt_pos"),
        CheckConstraint("latency_ms is null or latency_ms >= 0", name="runs_latency_nonneg"),
        CheckConstraint(
            "tokens_in is null or tokens_in >= 0", name="runs_tokens_in_nonneg"
        ),
        CheckConstraint(
            "tokens_out is null or tokens_out >= 0", name="runs_tokens_out_nonneg"
        ),
        CheckConstraint("cost_usd is null or cost_usd >= 0", name="runs_cost_nonneg"),
        CheckConstraint("input_hash like 'sha256:%'", name="runs_input_hash_fmt"),
        Index("runs_owner_created_idx", "owner_id", "created_at"),
        Index("runs_input_hash_idx", "input_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)

    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="running", server_default="running"
    )
    jd_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resume_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    rubric_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_hash: Mapped[str] = mapped_column(Text, nullable=False)

    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)

    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# ---------------------------------------------------------------------------
# 4. matches — 5 分项 + 证据（同 jd+resume 可多条：重跑语义）
# ---------------------------------------------------------------------------
class MatchRow(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(
            "total_score >= 0 and total_score <= 100", name="matches_total_range"
        ),
        _in_check("verdict", VERDICT_VALUES, "matches_verdict_enum"),
        CheckConstraint("input_hash like 'sha256:%'", name="matches_input_hash_fmt"),
        Index("matches_pair_idx", "jd_id", "resume_id", "created_at"),
        Index("matches_owner_idx", "owner_id", "created_at"),
        Index("matches_run_idx", "run_id"),
        Index("matches_input_hash_idx", "input_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    jd_id: Mapped[str] = mapped_column(String(36), nullable=False)
    resume_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)

    total_score: Mapped[float] = mapped_column(Float, nullable=False)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)

    subscores: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    rubric_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="rubric-v1.0.0"
    )
    prompt_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="match-v1.0.0"
    )
    model: Mapped[str] = mapped_column(Text, nullable=False)
    input_hash: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---------------------------------------------------------------------------
# 5. applications — 投递看板（(owner, jd, resume) 唯一）
# ---------------------------------------------------------------------------
class ApplicationRow(Base):
    __tablename__ = "applications"
    __table_args__ = (
        _in_check("status", APPLICATION_STATUS_VALUES, "applications_status_enum"),
        CheckConstraint(
            "channel is null or length(channel) <= 80", name="applications_channel_len"
        ),
        CheckConstraint(
            "notes is null or length(notes) <= 4000", name="applications_notes_len"
        ),
        UniqueConstraint(
            "owner_id", "jd_id", "resume_id", name="applications_owner_pair_uniq"
        ),
        Index("applications_owner_status_idx", "owner_id", "status"),
        Index("applications_owner_next_idx", "owner_id", "next_action_at"),
        Index("applications_match_idx", "match_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)

    match_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    jd_id: Mapped[str] = mapped_column(String(36), nullable=False)
    resume_id: Mapped[str] = mapped_column(String(36), nullable=False)

    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="todo", server_default="todo"
    )
    channel: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_action_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


ALL_TABLES = (JDRow, ResumeRow, RunRow, MatchRow, ApplicationRow)
