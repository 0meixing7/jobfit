"""抽取链路：严格 Pydantic 校验 + 语义校验 + 失败回灌重试 1 次。

契约依据:
  * docs/contracts.md §4.1（调用形态 / 重试 / 禁止改写原文）
  * docs/contracts.md §4.2「Schema 之外的强制校验」（服务端做）
  * docs/contracts.md §4.4（简历侧：years_experience 由服务端重算）

失败语义:
  * 结构/语义校验两次都不过 → ``ExtractionInvalidJSON`` → 422 EXTRACTION_INVALID_JSON
  * 模型/网络失败 → ``ExtractionUnavailable``     → 502 EXTRACTION_FAILED
两个都不是 500。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator

from pydantic import ValidationError

from jobfit_api.extract_schemas import (
    JDExtractionStored,
    ResumeExtraction,
    is_placeholder,
)
from jobfit_api.llm.base import LLMClient, LLMError
from jobfit_api.normalize import fold, is_substring, search_case_insensitive
from jobfit_api.services.extraction_salvage import (
    salvage_jd_extraction,
    salvage_resume_extraction,
)

MAX_ATTEMPTS = 2  # 首次 + 回灌重试 1 次（契约 §4.1）

JD_TASK = "extract_jd"
RESUME_TASK = "extract_resume"

JD_SCHEMA_VERSION = "jd-extract-schema-v1"
RESUME_SCHEMA_VERSION = "resume-extract-schema-v1"

JD_INSTRUCTIONS = (
    "只输出 JSON；所有 quote 从 raw_text 逐字复制（>=6 字符，不要把两段拼在一起）；"
    "无法确定的字段填 null；数组没有内容填 []；不要编造公司名或技能；"
    "missing 值禁止输出 N/A/未提及 之类占位符；"
    "只允许 allowed_fields 里列出的字段，不要输出解释性键（如 missing/reasoning/confidence）；"
    "列表字段的每一条都必须形如 examples 里给出的对象，字段名只能用 item_fields 列出的那些"
    "（技能条目必须是 {name, quote}，不要用 skill/text/keyword 当键名）。"
)
RESUME_INSTRUCTIONS = (
    "只输出 JSON；所有 evidence_quote / quote 从 raw_text 逐字复制；"
    "无法确定的字段填 null；不要编造经历、公司或时间；"
    "只允许 allowed_fields 里列出的字段，不要输出额外键；"
    "列表字段的每一条都必须形如 examples 里给出的对象，字段名只能用 item_fields 列出的那些。"
)

# ---------------------------------------------------------------------------
# 枚举的合法取值（契约 §4.2 / §4.4 只有这几个英文值）。
# 真实 deepseek-chat 经常输出中文（"本科"/"全职"/"年限"），所以：
#   1) 首次调用就把 enum_values 放进 payload，让模型知道只收英文；
#   2) 服务端再做一层归一化（normalize_*_enums），绝不因为中文值 502、也不静默丢字段。
# 枚举本身**不扩**（仍然只有这 6 个值），只是把同义写法映射回来。
# ---------------------------------------------------------------------------
EDUCATION_VALUES = ["none", "associate", "bachelor", "master", "phd", "unknown"]
SENIORITY_VALUES = ["intern", "junior", "mid", "senior", "staff", "unknown"]
EMPLOYMENT_VALUES = ["full_time", "part_time", "intern", "contract", "unknown"]
LANGUAGE_VALUES = ["zh", "en"]
HARD_KIND_VALUES = [
    "years",
    "education",
    "certificate",
    "language",
    "location",
    "work_auth",
    "other",
]

JD_ENUM_VALUES: dict[str, list[str]] = {
    "seniority": SENIORITY_VALUES,
    "employment_type": EMPLOYMENT_VALUES,
    "education_min": EDUCATION_VALUES,
    "language": LANGUAGE_VALUES,
    "hard_requirements[].kind": HARD_KIND_VALUES,
}

RESUME_ENUM_VALUES: dict[str, list[str]] = {
    "highest_education": EDUCATION_VALUES,
}

# 非枚举类的结构约束（同样从第一次调用就告诉模型，减少"因为数量/长度不合规"的重试）
JD_SCHEMA_HINTS: dict[str, str] = {
    "keywords": "3..20 条，term 必须出现在 raw_text 中（否则会被丢弃）",
    "must_skills": "0..20 条；nice_skills 0..20 条",
    "hard_requirements": "0..12 条，id 形如 hr_1、hr_2；kind 见 enum_values",
    "bonus_items": "0..10 条",
    "responsibilities": "0..15 条",
    "quote": "所有 quote 必须从 raw_text 逐字复制，6..120 字符；不要跨句拼接、不要补空格",
}
RESUME_SCHEMA_HINTS: dict[str, str] = {
    "skills": "0..60 条，evidence_quote 从 raw_text 逐字复制（4..120 字符）",
    "experiences": "0..20 条，start/end 形如 2022-06，end 为 null 表示在职",
    "projects": "0..20 条，quote 从 raw_text 逐字复制",
    "certificates": "0..20 条字符串",
    "languages": "0..10 条字符串",
}

# 允许的顶层字段（写进 payload；模型多给的键会被服务端忽略并记录，不会整单失败）
JD_ALLOWED_FIELDS: list[str] = [
    "company",
    "title",
    "location",
    "seniority",
    "employment_type",
    "years_min",
    "years_max",
    "education_min",
    "must_skills",
    "nice_skills",
    "hard_requirements",
    "bonus_items",
    "keywords",
    "responsibilities",
    "language",
]
RESUME_ALLOWED_FIELDS: list[str] = [
    "name",
    "years_experience",
    "highest_education",
    "skills",
    "experiences",
    "projects",
    "certificates",
    "languages",
]

# 列表条目的"正确示例对象"（t12：只列字段名对模型帮助有限，给对象更有效）
JD_EXAMPLES: dict[str, Any] = {
    "must_skills": [{"name": "Python", "quote": "熟练掌握 Python"}],
    "nice_skills": [{"name": "Kubernetes", "quote": "有 Kubernetes 生产经验"}],
    "hard_requirements": [
        {
            "id": "hr_1",
            "text": "3 年以上后端经验",
            "kind": "years",
            "quote": "3 年以上后端经验",
        }
    ],
    "bonus_items": [{"text": "有论文或开源项目", "quote": "有论文或开源项目"}],
    "keywords": [
        {"term": "Python", "weight": 3},
        {"term": "RAG", "weight": 2},
        {"term": "Agent", "weight": 1},
    ],
    "responsibilities": [
        {"text": "构建 Agent 工作流", "quote": "构建和优化 Agent 工作流"}
    ],
}
JD_ITEM_FIELDS: dict[str, list[str]] = {
    "must_skills[]": ["name", "quote"],
    "nice_skills[]": ["name", "quote"],
    "hard_requirements[]": ["id", "text", "kind", "quote"],
    "bonus_items[]": ["text", "quote"],
    "keywords[]": ["term", "weight"],
    "responsibilities[]": ["text", "quote"],
}
RESUME_EXAMPLES: dict[str, Any] = {
    "skills": [
        {"name": "Python", "years": 3.0, "evidence_quote": "Python 3.10+"}
    ],
    "experiences": [
        {
            "company": "某科技公司",
            "title": "AI 应用开发工程师",
            "start": "2022-06",
            "end": None,
            "highlights": [{"text": "做了什么", "quote": "逐字原文"}],
        }
    ],
    "projects": [
        {"name": "agent-bench", "summary": "一句话简介", "quote": "逐字原文"}
    ],
}
RESUME_ITEM_FIELDS: dict[str, list[str]] = {
    "skills[]": ["name", "years", "evidence_quote"],
    "experiences[]": ["company", "title", "start", "end", "highlights"],
    "experiences[].highlights[]": ["text", "quote"],
    "projects[]": ["name", "summary", "quote"],
}

# 同义写法 → 契约枚举。按顺序匹配（先具体后泛化），命中即返回。
_EDUCATION_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("phd", ("博士", "phd", "doctorate", "doctor")),
    ("master", ("硕士", "研究生", "master", "mba")),
    ("bachelor", ("本科", "学士", "bachelor", "undergraduate")),
    ("associate", ("大专", "专科", "高职", "associate", "college")),
    ("none", ("不限", "无要求", "不要求", "无学历要求", "none")),
    ("unknown", ("未提及", "未说明", "未知", "不清楚", "unknown", "n/a", "na")),
)
_SENIORITY_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("staff", ("资深专家", "专家", "架构师", "staff", "principal")),
    ("senior", ("高级", "资深", "senior")),
    ("mid", ("中级", "mid", "intermediate")),
    ("junior", ("初级", "应届", "校招", "junior", "graduate")),
    ("intern", ("实习生", "实习", "intern")),
    ("unknown", ("不限", "未提及", "unknown")),
)
_EMPLOYMENT_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("intern", ("实习生", "实习", "intern")),
    ("part_time", ("part_time", "兼职", "part time", "part-time", "parttime")),
    (
        "contract",
        ("contract", "外包", "合同", "劳务", "freelance"),
    ),
    (
        "full_time",
        ("full_time", "全职", "正式", "full time", "full-time", "fulltime"),
    ),
    ("unknown", ("不限", "未提及", "unknown")),
)
_LANGUAGE_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("zh", ("中文", "汉语", "简体", "chinese", "zh")),
    ("en", ("英文", "英语", "english", "en")),
)
_HARD_KIND_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("years", ("年限", "年及以上", "工作年限", "经验", "years", "experience")),
    ("education", ("学历", "教育", "education", "degree")),
    ("certificate", ("证书", "认证", "certificate", "certification")),
    ("language", ("语言", "language")),
    ("location", ("地点", "城市", "地区", "location", "city")),
    ("work_auth", ("签证", "工作许可", "身份", "work_auth", "visa", "authorization")),
    ("other", ("其他", "其它", "other")),
)


def _match_alias(
    value: Any,
    aliases: tuple[tuple[str, tuple[str, ...]], ...],
    fallback: str,
    *,
    canonical: tuple[str, ...] = (),
) -> str:
    """把任意写法映射到契约枚举；认不出就回退（默认 ``unknown``），绝不抛错。

    ``canonical`` 是契约枚举本身：值已经是合法英文枚举时直接放行，
    避免"full_time"这类带下划线的值被同义词表漏掉。
    """

    if value is None:
        return fallback
    text = fold(str(value))
    if not text:
        return fallback
    if text in canonical:
        return text
    for canonical_name, names in aliases:
        for name in names:
            if fold(name) in text:
                return canonical_name
    return fallback


def normalize_jd_enums(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """把 JD 抽取结果里的中文/变体枚举值归一成契约的英文值。

    返回 (归一化后的浅拷贝, 变更说明)，说明会进 ``warnings`` 并写进 run.payload 便于审计。
    **不丢字段**：认不出的值一律落 ``unknown``（kind 落 ``other``），交给后续规则处理。
    """

    if not isinstance(raw, dict):
        return raw, []
    data = copy.deepcopy(raw)
    notes: list[str] = []

    for field_name, aliases, canonical in (
        ("education_min", _EDUCATION_ALIASES, EDUCATION_VALUES),
        ("seniority", _SENIORITY_ALIASES, SENIORITY_VALUES),
        ("employment_type", _EMPLOYMENT_ALIASES, EMPLOYMENT_VALUES),
        ("language", _LANGUAGE_ALIASES, LANGUAGE_VALUES),
    ):
        if field_name not in data:
            continue
        before = data[field_name]
        after = _match_alias(
            before, aliases, "unknown", canonical=tuple(v.lower() for v in canonical)
        )
        if before != after:
            notes.append(f"{field_name}: {before!r} → {after}")
            data[field_name] = after

    requirements = data.get("hard_requirements")
    if isinstance(requirements, list):
        normalized_items = []
        for index, item in enumerate(requirements):
            if isinstance(item, dict):
                item = dict(item)
                before = item.get("kind")
                after = _match_alias(
                    before,
                    _HARD_KIND_ALIASES,
                    "other",
                    canonical=tuple(v.lower() for v in HARD_KIND_VALUES),
                )
                if before != after:
                    notes.append(
                        f"hard_requirements[{index}].kind: {before!r} → {after}"
                    )
                    item["kind"] = after
            normalized_items.append(item)
        data["hard_requirements"] = normalized_items

    return data, notes


def normalize_resume_enums(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """简历侧同款归一化（``highest_education`` 是同一个坑）。"""

    if not isinstance(raw, dict):
        return raw, []
    data = copy.deepcopy(raw)
    notes: list[str] = []

    if "highest_education" in data:
        before = data["highest_education"]
        after = _match_alias(
            before,
            _EDUCATION_ALIASES,
            "unknown",
            canonical=tuple(v.lower() for v in EDUCATION_VALUES),
        )
        if before != after:
            notes.append(f"highest_education: {before!r} → {after}")
            data["highest_education"] = after

    return data, notes


# ---------------------------------------------------------------------------
# 未知字段剔除 / 别名归一 / 逐条容错都在 extraction_salvage.py 里
# （t12：能修就修 → 修不了丢该条并记录 → 只有整单不可用才失败）
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class ExtractionValidationError(Exception):
    """单次抽取结果的校验失败（内部使用，用于回灌重试）。"""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__("extraction validation failed")
        self.issues = issues


class ExtractionInvalidJSON(Exception):
    """重试 1 次后仍不满足 schema → 422。"""

    def __init__(self, *, task: str, issues: list[dict[str, str]], attempts: int) -> None:
        super().__init__(f"{task} 抽取结果不满足 schema（已重试 {attempts - 1} 次）")
        self.task = task
        self.issues = issues
        self.attempts = attempts


class ExtractionUnavailable(Exception):
    """模型/网络失败 → 502。"""

    def __init__(self, *, task: str, message: str, attempts: int = 1) -> None:
        super().__init__(message)
        self.task = task
        self.message = message
        self.attempts = attempts


# ---------------------------------------------------------------------------
# 结果容器
# ---------------------------------------------------------------------------
@dataclass
class JDExtractionResult:
    extraction: JDExtractionStored
    attempts: int
    model: str
    latency_ms: int | None = None
    warnings: list[str] = field(default_factory=list)
    dropped_keywords: list[str] = field(default_factory=list)
    dropped_fields: list[str] = field(default_factory=list)
    dropped_items: list[dict[str, str]] = field(default_factory=list)
    aliased_items: list[str] = field(default_factory=list)


@dataclass
class ResumeExtractionResult:
    extraction: ResumeExtraction
    attempts: int
    model: str
    latency_ms: int | None = None
    warnings: list[str] = field(default_factory=list)
    dropped_fields: list[str] = field(default_factory=list)
    dropped_items: list[dict[str, str]] = field(default_factory=list)
    aliased_items: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# payload（模型输入，契约 §4.1）
# ---------------------------------------------------------------------------
def build_jd_payload(raw_text: str, source_url: str | None = None) -> dict[str, Any]:
    return {
        "task": JD_TASK,
        "schema_version": JD_SCHEMA_VERSION,
        "locale": "zh-CN",
        "instructions": JD_INSTRUCTIONS,
        # 首次调用就把合法枚举值给模型（重试时它随 payload 一起再发一次）
        "enum_values": JD_ENUM_VALUES,
        "schema_hints": JD_SCHEMA_HINTS,
        "allowed_fields": JD_ALLOWED_FIELDS,
        "item_fields": JD_ITEM_FIELDS,
        "examples": JD_EXAMPLES,
        "input": {"source_url": source_url, "raw_text": raw_text},
    }


def build_resume_payload(raw_text: str) -> dict[str, Any]:
    return {
        "task": RESUME_TASK,
        "schema_version": RESUME_SCHEMA_VERSION,
        "locale": "zh-CN",
        "instructions": RESUME_INSTRUCTIONS,
        "enum_values": RESUME_ENUM_VALUES,
        "schema_hints": RESUME_SCHEMA_HINTS,
        "allowed_fields": RESUME_ALLOWED_FIELDS,
        "item_fields": RESUME_ITEM_FIELDS,
        "examples": RESUME_EXAMPLES,
        "input": {"raw_text": raw_text},
    }


# ---------------------------------------------------------------------------
# 校验工具
# ---------------------------------------------------------------------------
def _format_loc(loc: tuple[Any, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out = f"{out}.{part}" if out else str(part)
    return out or "__root__"


def _pydantic_issues(exc: ValidationError) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for err in exc.errors()[:20]:
        issues.append(
            {"field": _format_loc(tuple(err.get("loc") or ())), "issue": str(err.get("msg"))}
        )
    return issues


def _quote_issue(field: str, quote: str, raw_text: str) -> dict[str, str] | None:
    if not quote:
        return {"field": field, "issue": "quote_empty"}
    if not is_substring(raw_text, quote):
        return {"field": field, "issue": "quote_not_substring"}
    return None


def iter_jd_quotes(extraction: JDExtractionStored) -> Iterator[tuple[str, str]]:
    for index, skill in enumerate(extraction.must_skills):
        yield f"must_skills[{index}].quote", skill.quote
    for index, skill in enumerate(extraction.nice_skills):
        yield f"nice_skills[{index}].quote", skill.quote
    for index, requirement in enumerate(extraction.hard_requirements):
        yield f"hard_requirements[{index}].quote", requirement.quote
    for index, bonus in enumerate(extraction.bonus_items):
        yield f"bonus_items[{index}].quote", bonus.quote
    for index, responsibility in enumerate(extraction.responsibilities):
        yield f"responsibilities[{index}].quote", responsibility.quote


def iter_resume_quotes(extraction: ResumeExtraction) -> Iterator[tuple[str, str]]:
    for index, skill in enumerate(extraction.skills):
        yield f"skills[{index}].evidence_quote", skill.evidence_quote
    for index, experience in enumerate(extraction.experiences):
        for h_index, highlight in enumerate(experience.highlights):
            yield (
                f"experiences[{index}].highlights[{h_index}].quote",
                highlight.quote,
            )
    for index, project in enumerate(extraction.projects):
        yield f"projects[{index}].quote", project.quote


# ---------------------------------------------------------------------------
# 简历年限重算（契约 §4.4 / rubric R-EXP-1：实习按 50% 折算）
# ---------------------------------------------------------------------------
def _parse_month(value: str) -> tuple[int, int]:
    year, month = value.split("-")
    year_i, month_i = int(year), int(month)
    if not 1 <= month_i <= 12:
        raise ValueError(f"invalid month: {value}")
    return year_i, month_i


def _is_internship(title: str) -> bool:
    lowered = (title or "").lower()
    return any(marker in lowered for marker in ("实习", "intern", "trainee"))


def recompute_years_experience(
    experiences: list[Any], *, now: datetime | None = None
) -> tuple[float | None, list[str]]:
    now = now or datetime.now(timezone.utc)
    warnings: list[str] = []
    months = 0.0
    for index, experience in enumerate(experiences):
        try:
            start_year, start_month = _parse_month(experience.start)
        except (ValueError, AttributeError):
            warnings.append(f"experiences[{index}].start 无法解析，已跳过该段年限")
            continue
        if experience.end:
            try:
                end_year, end_month = _parse_month(experience.end)
            except (ValueError, AttributeError):
                warnings.append(f"experiences[{index}].end 无法解析，已跳过该段年限")
                continue
        else:
            end_year, end_month = now.year, now.month
        span = (end_year * 12 + end_month) - (start_year * 12 + start_month)
        if span <= 0:
            span = 1
            warnings.append(f"experiences[{index}] 起止时间不合法，按 1 个月计")
        factor = 0.5 if _is_internship(experience.title) else 1.0
        months += span * factor
    if months <= 0:
        return None, warnings
    return round(min(months / 12.0, 50.0), 1), warnings


# ---------------------------------------------------------------------------
# 校验：JD
# ---------------------------------------------------------------------------
def validate_jd_extraction(raw: dict[str, Any], raw_text: str) -> JDExtractionResult:
    """结构 + 语义校验；不过则抛 ``ExtractionValidationError``（用于回灌重试）。"""

    data, enum_notes = normalize_jd_enums(raw)
    # 别名归一（skill→name 等）→ 剔除未知键 → 补 id/kind/weight → 逐条校验（单条失败只丢该条）
    data, report = salvage_jd_extraction(data)

    try:
        # 用读侧模型（keywords 允许少于 3 条）：服务端丢弃「term 不在原文」的关键词后可能不足 3 条
        extraction = JDExtractionStored.model_validate(data)
    except ValidationError as exc:
        raise ExtractionValidationError(_pydantic_issues(exc)) from exc

    warnings: list[str] = [*enum_notes, *report.warnings()]

    # 契约 §4.2-5：占位值不允许出现在契约字段里
    updates: dict[str, Any] = {}
    if is_placeholder(extraction.company):
        updates["company"] = None
    if is_placeholder(extraction.location):
        updates["location"] = None
    if is_placeholder(extraction.title):
        raise ExtractionValidationError(
            [{"field": "title", "issue": "placeholder_value"}]
        )

    # 契约 §4.2-1：每个 quote 必须是 raw_text 逐字子串
    issues = [
        issue
        for field_name, quote in iter_jd_quotes(extraction)
        if (issue := _quote_issue(field_name, quote, raw_text)) is not None
    ]
    if issues:
        raise ExtractionValidationError(issues)

    # 契约 §4.2-3：years_max >= years_min，否则置 null
    if (
        extraction.years_min is not None
        and extraction.years_max is not None
        and extraction.years_max < extraction.years_min
    ):
        updates["years_max"] = None
        warnings.append("years_max < years_min，已置 null")

    # 契约 §4.2-4：must_skills 按归一化 name 去重
    seen: set[str] = set()
    deduped = []
    for skill in extraction.must_skills:
        key = fold(skill.name)
        if key in seen:
            warnings.append(f"must_skills 重复项已丢弃：{skill.name}")
            continue
        seen.add(key)
        deduped.append(skill)
    if len(deduped) != len(extraction.must_skills):
        updates["must_skills"] = deduped

    # 契约 §4.2-2：keywords 的 term 必须出现在 raw_text，否则丢弃并计数
    kept_keywords = []
    dropped_keywords: list[str] = []
    for keyword in extraction.keywords:
        if search_case_insensitive(raw_text, keyword.term) >= 0:
            kept_keywords.append(keyword)
        else:
            dropped_keywords.append(keyword.term)
    if dropped_keywords:
        updates["keywords"] = kept_keywords
        warnings.append(
            "关键词不在 JD 原文中，已丢弃：" + "、".join(dropped_keywords)
        )

    if updates:
        extraction = extraction.model_copy(update=updates)

    # 整单可用的底线（t12 收窄后的唯一硬条件）：抽不到任何技能也抽不到任何硬性要求，
    # 这份结果拿去评分没有意义 → 交给重试，两次都这样就 422/502。
    if (
        not extraction.must_skills
        and not extraction.nice_skills
        and not extraction.hard_requirements
    ):
        raise ExtractionValidationError(
            [
                {
                    "field": "must_skills",
                    "issue": "抽取结果里没有任何技能或硬性要求（整单不可用）",
                }
            ]
        )

    return JDExtractionResult(
        extraction=extraction,
        attempts=1,
        model="",
        warnings=warnings,
        dropped_keywords=dropped_keywords,
        dropped_fields=report.unknown_fields,
        dropped_items=report.dropped_items,
        aliased_items=report.aliased_items,
    )


# ---------------------------------------------------------------------------
# 校验：简历
# ---------------------------------------------------------------------------
def validate_resume_extraction(
    raw: dict[str, Any], raw_text: str
) -> ResumeExtractionResult:
    data, enum_notes = normalize_resume_enums(raw)
    data, report = salvage_resume_extraction(data)

    try:
        extraction = ResumeExtraction.model_validate(data)
    except ValidationError as exc:
        raise ExtractionValidationError(_pydantic_issues(exc)) from exc

    issues = [
        issue
        for field_name, quote in iter_resume_quotes(extraction)
        if (issue := _quote_issue(field_name, quote, raw_text)) is not None
    ]
    if issues:
        raise ExtractionValidationError(issues)

    warnings: list[str] = [*enum_notes, *report.warnings()]
    updates: dict[str, Any] = {}
    if is_placeholder(extraction.name):
        updates["name"] = None

    server_years, year_warnings = recompute_years_experience(extraction.experiences)
    warnings.extend(year_warnings)
    model_years = extraction.years_experience
    if server_years is not None and (
        model_years is None or abs(model_years - server_years) > 0.5
    ):
        warnings.append(
            f"years_experience 以服务端重算为准：{server_years}（模型值 {model_years}）"
        )
        updates["years_experience"] = server_years

    if updates:
        extraction = extraction.model_copy(update=updates)

    return ResumeExtractionResult(
        extraction=extraction,
        attempts=1,
        model="",
        warnings=warnings,
        dropped_fields=report.unknown_fields,
        dropped_items=report.dropped_items,
        aliased_items=report.aliased_items,
    )


# ---------------------------------------------------------------------------
# 抽取主流程（首次 + 回灌重试 1 次）
# ---------------------------------------------------------------------------
def _run_with_retry(
    *,
    llm: LLMClient,
    task: str,
    payload: dict[str, Any],
    validate,
    raw_text: str,
):
    issues: list[dict[str, str]] = []
    latencies: list[int] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempt_payload = dict(payload)
        if issues:
            # 契约 §4.1：把校验错误回灌给模型；enum_values 已在 payload 里，
            # 这里再明确点名"只能用英文枚举值"，让重试有的放矢。
            attempt_payload["validation_errors"] = issues
            attempt_payload["instructions"] = (
                f"{payload.get('instructions', '')}"
                " 上一轮输出未通过校验：请按 validation_errors 逐条修正；"
                "enum_values 中列出的字段必须只取其中的英文枚举值"
                "（中文/同义词会被服务端归一化，但仍应输出英文）。"
            )
        try:
            response = llm.complete_json(
                task=task, payload=attempt_payload, attempt=attempt
            )
        except LLMError as exc:
            raise ExtractionUnavailable(
                task=task, message=str(exc), attempts=attempt
            ) from exc
        if response.latency_ms:
            latencies.append(int(response.latency_ms))
        try:
            result = validate(response.data, raw_text)
        except ExtractionValidationError as exc:
            issues = exc.issues
            continue
        result.attempts = attempt
        result.model = response.model or getattr(llm, "model_name", "")
        result.latency_ms = sum(latencies) if latencies else None
        return result
    raise ExtractionInvalidJSON(task=task, issues=issues, attempts=MAX_ATTEMPTS)


def extract_jd(
    llm: LLMClient, raw_text: str, *, source_url: str | None = None
) -> JDExtractionResult:
    return _run_with_retry(
        llm=llm,
        task=JD_TASK,
        payload=build_jd_payload(raw_text, source_url),
        validate=validate_jd_extraction,
        raw_text=raw_text,
    )


def extract_resume(llm: LLMClient, raw_text: str) -> ResumeExtractionResult:
    return _run_with_retry(
        llm=llm,
        task=RESUME_TASK,
        payload=build_resume_payload(raw_text),
        validate=validate_resume_extraction,
        raw_text=raw_text,
    )
