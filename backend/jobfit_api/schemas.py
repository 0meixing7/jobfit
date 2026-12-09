"""HTTP 层 Pydantic 模型（请求体 / 响应体）。

响应字段与 docs/contracts.md 逐字对齐：
  * POST  /jds                  → contract §3.3（201）
  * POST  /matches              → contract §3.10（201）
  * GET   /applications         → contract §3.15（200）
  * PATCH /applications/{id}    → contract §3.16（200，item 结构同 §3.15）

注意：``extra="forbid"`` 让我们自己的响应体一旦多字段/少字段就立刻炸（500），
避免静默偏离契约。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from jobfit_api.config import (
    JD_PROMPT_VERSION,
    MATCH_PROMPT_VERSION,
    RUBRIC_VERSION,
)
from jobfit_api.extract_schemas import JDExtractionStored

ApplicationStatus = Literal["todo", "applied", "interview", "offer", "rejected", "ghosted"]
Verdict = Literal["match", "partial", "mismatch"]
Dimension = Literal["skills", "experience", "keywords", "hard_requirements", "bonus"]
Severity = Literal["blocker", "high", "medium", "low"]


# ---------------------------------------------------------------------------
# 请求体
# ---------------------------------------------------------------------------
class JDCreateRequest(BaseModel):
    """contract §3.3 POST /jds。"""

    model_config = ConfigDict(extra="forbid")

    raw_text: str = Field(min_length=1)
    source_url: str | None = Field(default=None, pattern=r"^https?://")
    source_platform: str | None = Field(default=None, max_length=80)
    company: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    extract: bool = True


class ResumeCreateRequest(BaseModel):
    """contract §3.8 POST /resumes。"""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    raw_text: str = Field(min_length=1)
    extract: bool = True


class MatchCreateRequest(BaseModel):
    """contract §3.10 POST /matches。"""

    model_config = ConfigDict(extra="forbid")

    jd_id: UUID
    resume_id: UUID
    strict_evidence: bool = True
    rubric_version: str = Field(default=RUBRIC_VERSION)


class ApplicationPatchRequest(BaseModel):
    """contract §3.16 PATCH /applications/{id}（所有字段可选，至少给一个）。"""

    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus | None = None
    next_action_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=4000)
    expected_updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# 响应体：POST /jds
# ---------------------------------------------------------------------------
class JDDetail(BaseModel):
    """contract §3.5：单个 JD 完整对象 = §3.3 响应体去掉 ``deduped``。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    owner_id: str
    company: str | None
    title: str
    location: str | None
    seniority: str
    employment_type: str
    years_min: float | None
    years_max: float | None
    education_min: str
    source_url: str | None
    source_platform: str | None
    content_hash: str
    raw_text: str
    extract_status: str
    extract_error: str | None
    extract_model: str | None
    prompt_version: str
    extracted: JDExtractionStored | None
    created_at: str
    updated_at: str


class JDResponse(JDDetail):
    """contract §3.3：``POST /jds`` 的 201 响应体（= JDDetail + ``deduped``）。"""

    deduped: bool


# ---------------------------------------------------------------------------
# 响应体：POST /matches
# ---------------------------------------------------------------------------
class SubscoreBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight: float
    score: float
    raw: dict[str, Any]


class Subscores(BaseModel):
    """契约 §5.2：key 固定，缺一不可。"""

    model_config = ConfigDict(extra="forbid")

    skills: SubscoreBlock
    experience: SubscoreBlock
    keywords: SubscoreBlock
    hard_requirements: SubscoreBlock
    bonus: SubscoreBlock


class EvidenceItem(BaseModel):
    """契约 §5.3 / rubric §4.1。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    dimension: Dimension
    claim: str
    jd_quote: str
    resume_quote: str
    jd_span: list[int] | None
    resume_span: list[int] | None
    verified: bool


class GapItem(BaseModel):
    """契约 §5.5。"""

    model_config = ConfigDict(extra="forbid")

    dimension: Dimension
    item: str
    severity: Severity
    note: str


class Verification(BaseModel):
    """契约 §5.4 / rubric §4.3。"""

    model_config = ConfigDict(extra="forbid")

    checked_quotes: int
    verified_quotes: int
    dropped_unverified: int
    evidence_complete: bool
    dimensions_without_evidence: list[str]


class MatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    jd_id: str
    resume_id: str
    run_id: str
    rerun_of: str | None = None
    total_score: float
    verdict: Verdict
    subscores: Subscores
    gaps: list[GapItem]
    evidence: list[EvidenceItem]
    verification: Verification
    rubric_version: str
    prompt_version: str = MATCH_PROMPT_VERSION
    model: str
    input_hash: str
    latency_ms: int | None
    created_at: str


# ---------------------------------------------------------------------------
# 响应体：GET /applications、PATCH /applications/{id}
# ---------------------------------------------------------------------------
class ApplicationJD(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str | None
    title: str | None


class ApplicationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    jd_id: str
    resume_id: str
    status: ApplicationStatus
    channel: str | None
    applied_at: str | None
    next_action_at: str | None
    notes: str | None
    jd: ApplicationJD
    total_score: float | None
    updated_at: str


class CountsByStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    todo: int
    applied: int
    interview: int
    offer: int
    rejected: int
    ghosted: int


class ApplicationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ApplicationItem]
    total: int
    limit: int
    offset: int
    counts_by_status: CountsByStatus


# ---------------------------------------------------------------------------
# 响应体：GET /resumes、GET /resumes/{id}（contract §3.9）
# ---------------------------------------------------------------------------
class ResumeListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    years_experience: float | None
    highest_education: str
    extract_status: str
    is_default: bool
    skill_count: int
    created_at: str


class ResumeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ResumeListItem]
    total: int
    limit: int
    offset: int


class ResumeDetail(BaseModel):
    """contract §3.8 的 201 响应体去掉 ``deduped``。

    ``skills`` / ``experiences`` 是抽取结果原样透传（§4.4 结构），这里按 dict 列表放行，
    避免"落库数据比输入 schema 宽一点就被判 500"（同 JDExtractionStored 的教训）。
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    owner_id: str
    name: str
    years_experience: float | None
    highest_education: str
    skills: list[dict[str, Any]]
    experiences: list[dict[str, Any]]
    extract_status: str
    extract_error: str | None
    is_default: bool
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# 请求/响应体：POST /applications（contract §3.14）
# ---------------------------------------------------------------------------
class ApplicationCreateRequest(BaseModel):
    """``match_id`` 可省（手填投递），``jd_id`` / ``resume_id`` 必填。"""

    model_config = ConfigDict(extra="forbid")

    match_id: UUID | None = None
    jd_id: UUID
    resume_id: UUID
    status: ApplicationStatus = "todo"
    channel: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=4000)


class ApplicationCreated(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    match_id: str | None
    jd_id: str
    resume_id: str
    status: ApplicationStatus
    channel: str | None
    applied_at: str | None
    next_action_at: str | None
    notes: str | None
    jd: ApplicationJD
    total_score: float | None
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# 响应体：GET /jds（contract §3.4）、POST /jds/{id}/extract（contract §3.6）
# ---------------------------------------------------------------------------
class JDSummary(BaseModel):
    """JD 列表项。

    取值口径 = 契约 §3.4 的摘要字段 ∪ captain t14 要求的字段
    （employment_type / years_max / education_min），见 README §18。
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    company: str | None
    title: str
    location: str | None
    seniority: str
    employment_type: str
    years_min: float | None
    years_max: float | None
    education_min: str
    extract_status: str
    source_platform: str | None
    created_at: str


class JDListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[JDSummary]
    total: int
    limit: int
    offset: int


class JDExtractRequest(BaseModel):
    """contract §3.6 ``POST /jds/{id}/extract``。

    **请求体整体可选**（前端 `reExtractJd` 就是不带 body 发的）：
    不带 body ≡ ``{"force": false}``。
    ``force=false`` 且该 JD 已抽取成功时直接返回既有结果（不重复消耗模型额度）；
    失败/未抽取的状态下照常重新抽。
    """

    model_config = ConfigDict(extra="forbid")

    force: bool = False
    prompt_version: str = JD_PROMPT_VERSION


# ---------------------------------------------------------------------------
# 响应体：GET /matches（contract §3.11）、POST /matches/{id}/rerun（§3.13）
# ---------------------------------------------------------------------------
class MatchSummary(BaseModel):
    """匹配列表摘要：**不带 evidence / gaps / verification**（证据可能几十 KB）。

    captain t14 要求在这 8 个字段（§3.11 示例）之外再带 ``subscores`` 与 ``rerun_of``，
    供前端「稳定性对比」列表直接渲染，见 README §18。
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    jd_id: str
    resume_id: str
    run_id: str
    total_score: float
    verdict: Verdict
    subscores: Subscores
    rubric_version: str
    created_at: str
    rerun_of: str | None


class MatchListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MatchSummary]
    total: int
    limit: int
    offset: int


class MatchRerunRequest(BaseModel):
    """contract §3.13 ``POST /matches/{id}/rerun``。"""

    model_config = ConfigDict(extra="forbid")

    rubric_version: str = RUBRIC_VERSION
    prompt_version: str = Field(default=MATCH_PROMPT_VERSION, max_length=60)
