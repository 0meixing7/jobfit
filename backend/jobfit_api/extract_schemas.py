"""抽取结果的严格 Pydantic 校验模型（contract §4.2 / §4.4）。

要求（契约原文）:
  * ``additionalProperties: false`` → ``extra="forbid"``
  * 类型/枚举/长度/数量边界全部落到模型上 → ``strict=True``
  * 缺失字段一律 null / [] / unknown，不允许 "N/A"、"未提及" 等占位值（由服务层清洗）

这层只做「结构」校验；「quote 必须是 raw_text 逐字子串」等语义校验在
``jobfit_api.services.extraction`` 里做（契约 §4.2 的 Schema 之外强制校验）。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# 抽取结果来自外部模型（不可控输入）：多一个键就整单 502 是不可接受的
# （真实 deepseek-chat 会返回 `missing` / `reasoning` / 嵌套的 `confidence` 之类）。
# 所以抽取侧模型一律 extra="ignore"，未知字段由 services/extraction_salvage.py 的
# 在**校验前**剔除并记录进 warnings / runs.payload（可审计）。
# 对外的 API 响应模型仍然 extra="forbid"（契约约束要严，见 schemas.py）。
MODEL_OUTPUT = ConfigDict(extra="ignore", strict=True)

Seniority = Literal["intern", "junior", "mid", "senior", "staff", "unknown"]
EmploymentType = Literal["full_time", "part_time", "intern", "contract", "unknown"]
EducationLevel = Literal["none", "associate", "bachelor", "master", "phd", "unknown"]
HardKind = Literal[
    "years",
    "education",
    "certificate",
    "language",
    "location",
    "work_auth",
    "other",
]
Language = Literal["zh", "en"]


class SkillQuote(BaseModel):
    model_config = MODEL_OUTPUT

    name: str = Field(min_length=1, max_length=60)
    quote: str = Field(min_length=6, max_length=120)


class HardRequirement(BaseModel):
    model_config = MODEL_OUTPUT

    id: str = Field(pattern=r"^hr_[0-9]+$")
    text: str = Field(min_length=2, max_length=120)
    kind: HardKind
    quote: str = Field(min_length=6, max_length=120)


class BonusItem(BaseModel):
    model_config = MODEL_OUTPUT

    text: str = Field(min_length=2, max_length=120)
    quote: str = Field(min_length=6, max_length=120)


class Keyword(BaseModel):
    model_config = MODEL_OUTPUT

    term: str = Field(min_length=1, max_length=40)
    weight: int = Field(ge=1, le=3)


class Responsibility(BaseModel):
    model_config = MODEL_OUTPUT

    text: str = Field(min_length=2, max_length=200)
    quote: str = Field(min_length=6, max_length=120)


class JDExtraction(BaseModel):
    """``jd-extract-schema-v1``：JD 结构化抽取结果。"""

    model_config = MODEL_OUTPUT

    company: str | None = Field(default=None, max_length=120)
    title: str = Field(min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=120)
    seniority: Seniority
    employment_type: EmploymentType
    years_min: float | None = Field(default=None, ge=0, le=40)
    years_max: float | None = Field(default=None, ge=0, le=40)
    education_min: EducationLevel
    must_skills: list[SkillQuote] = Field(default_factory=list, max_length=20)
    nice_skills: list[SkillQuote] = Field(default_factory=list, max_length=20)
    hard_requirements: list[HardRequirement] = Field(default_factory=list, max_length=12)
    bonus_items: list[BonusItem] = Field(default_factory=list, max_length=10)
    keywords: list[Keyword] = Field(min_length=3, max_length=20)
    responsibilities: list[Responsibility] = Field(default_factory=list, max_length=15)
    language: Language


# ---------------------------------------------------------------------------
# 简历侧（contract §4.4 resume-extract-schema-v1）
# 注：MVP 无 POST /resumes 端点，该模型供种子脚本 / 测试 fixture 与评分链路使用。
# ---------------------------------------------------------------------------
MonthStr = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}$")]


class ResumeHighlight(BaseModel):
    model_config = MODEL_OUTPUT

    text: str = Field(min_length=2, max_length=300)
    quote: str = Field(min_length=4, max_length=120)


class ResumeSkill(BaseModel):
    model_config = MODEL_OUTPUT

    name: str = Field(min_length=1, max_length=60)
    years: float | None = Field(default=None, ge=0, le=50)
    evidence_quote: str = Field(min_length=4, max_length=120)


class ResumeExperience(BaseModel):
    model_config = MODEL_OUTPUT

    company: str = Field(max_length=120)
    title: str = Field(max_length=120)
    start: MonthStr
    end: MonthStr | None = None
    highlights: list[ResumeHighlight] = Field(default_factory=list, max_length=20)


class ResumeProject(BaseModel):
    model_config = MODEL_OUTPUT

    name: str = Field(max_length=120)
    summary: str = Field(max_length=500)
    quote: str = Field(min_length=4, max_length=200)


class ResumeExtraction(BaseModel):
    """``resume-extract-schema-v1``：简历结构化抽取结果。"""

    model_config = MODEL_OUTPUT

    name: str | None = Field(default=None, max_length=60)
    years_experience: float | None = Field(default=None, ge=0, le=50)
    highest_education: EducationLevel
    skills: list[ResumeSkill] = Field(default_factory=list, max_length=60)
    experiences: list[ResumeExperience] = Field(default_factory=list, max_length=20)
    projects: list[ResumeProject] = Field(default_factory=list, max_length=20)
    certificates: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list, max_length=20
    )
    languages: list[Annotated[str, Field(max_length=60)]] = Field(
        default_factory=list, max_length=10
    )


class JDExtractionStored(JDExtraction):
    """读取**已落库**的抽取结果时用的模型。

    与输入 schema 的唯一差别：``keywords`` 允许少于 3 条。原因是服务端会丢弃
    「term 不在 JD 原文」的关键词（契约 §4.2-2），丢弃后合法结果可能不足 3 条；
    若读取时仍用输入 schema，会把已通过校验的数据判成不可用。
    """

    keywords: list[Keyword] = Field(default_factory=list)


# 占位值（契约 §4.2 第 5 条：不允许输出这些值）
PLACEHOLDER_VALUES = frozenset(
    {
        "",
        "n/a",
        "na",
        "none",
        "null",
        "nil",
        "未知",
        "未提及",
        "未提供",
        "不详",
        "无",
        "不明",
        "-",
        "--",
        "—",
    }
)


def is_placeholder(value: str | None) -> bool:
    if value is None:
        return True
    return value.strip().lower() in PLACEHOLDER_VALUES
