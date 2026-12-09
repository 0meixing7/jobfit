"""模型输出的逐条容错（t12）：别名归一 + 未知字段剔除 + 单条失败只丢该条。

背景：真实 deepseek-chat 的输出结构会漂移——
  * 多字段：`missing` / `reasoning` / 嵌套 `confidence`（t11 已处理）；
  * 字段异名：`must_skills[].skill|text|keyword` 代替 `name`（t12）；
  * 整条坏掉：某个 item 缺 `name` 或缺 `quote`。

所以这一层的原则是：**能修就修、修不了就丢该条并记录，只有整单不可用才失败**。
对外契约的字段定义不变（docs/contracts.md 一个字没改），这里只做"入参清洗"。

注意：证据校验（quote 必须逐字子串 + span 一致）**不在这里**，也绝不因此放宽，
见 services/scoring.py 的 verify_evidence / reverify_result。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, get_args

from pydantic import BaseModel, ValidationError

from jobfit_api.extract_schemas import (
    BonusItem,
    HardRequirement,
    JDExtraction,
    Keyword,
    Responsibility,
    ResumeExperience,
    ResumeExtraction,
    ResumeProject,
    ResumeSkill,
    SkillQuote,
)

# ---------------------------------------------------------------------------
# 别名表：模型爱用的同义键 → 契约键（契约键已存在时不动）
# ---------------------------------------------------------------------------
JD_TOP_ALIASES: dict[str, tuple[str, ...]] = {
    "company": ("company_name", "org", "employer"),
    "title": ("job_title", "position", "position_name", "job", "role_title"),
    "location": ("city", "work_location", "job_location"),
    "seniority": ("level", "job_level"),
    "employment_type": ("employment", "job_type", "hire_type"),
    "years_min": ("min_years", "years_required", "years"),
    "years_max": ("max_years",),
    "education_min": ("education", "degree", "min_education"),
    "language": ("lang",),
}

RESUME_TOP_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("candidate_name", "full_name"),
    "years_experience": ("years", "work_years", "experience_years"),
    "highest_education": ("education", "degree"),
}

_COMMON_ITEM_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("skill", "skill_name", "text", "keyword", "key", "title"),
    "quote": ("evidence", "evidence_quote", "source_text", "quote_text", "original"),
}

JD_ITEM_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "must_skills": _COMMON_ITEM_ALIASES,
    "nice_skills": _COMMON_ITEM_ALIASES,
    "hard_requirements": {
        "text": ("item", "requirement", "description", "title", "content"),
        "quote": _COMMON_ITEM_ALIASES["quote"],
        "kind": ("type", "category"),
        "id": ("requirement_id", "hr_id", "index"),
    },
    "bonus_items": {
        "text": ("item", "requirement", "description", "content"),
        "quote": _COMMON_ITEM_ALIASES["quote"],
    },
    "keywords": {
        "term": ("keyword", "word", "name", "text"),
        "weight": ("score", "importance", "priority"),
    },
    "responsibilities": {
        "text": ("item", "responsibility", "description", "content"),
        "quote": _COMMON_ITEM_ALIASES["quote"],
    },
}

RESUME_ITEM_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "skills": {
        "name": ("skill", "skill_name", "text"),
        "evidence_quote": ("quote", "evidence", "source_text"),
    },
    "projects": {
        "name": ("project", "project_name", "title"),
        "summary": ("description", "desc"),
        "quote": ("evidence", "evidence_quote", "source_text"),
    },
    "experiences": {
        "company": ("company_name", "org", "employer"),
        "title": ("position", "job_title", "role"),
        "start": ("start_date", "from", "begin"),
        "end": ("end_date", "to", "finish"),
        "highlights": ("achievements", "points", "items"),
    },
}

# 列表字段 → 单条模型（逐条校验用）
JD_LIST_MODELS: dict[str, type[BaseModel]] = {
    "must_skills": SkillQuote,
    "nice_skills": SkillQuote,
    "hard_requirements": HardRequirement,
    "bonus_items": BonusItem,
    "keywords": Keyword,
    "responsibilities": Responsibility,
}
RESUME_LIST_MODELS: dict[str, type[BaseModel]] = {
    "skills": ResumeSkill,
    "experiences": ResumeExperience,
    "projects": ResumeProject,
}
# 简历里的字符串列表 → 单项最大长度（超长/非字符串的单条丢掉）
RESUME_STRING_LISTS: dict[str, int] = {"certificates": 120, "languages": 60}

_WEIGHT_WORDS: dict[str, int] = {
    "high": 3,
    "critical": 3,
    "must": 3,
    "medium": 2,
    "mid": 2,
    "normal": 2,
    "low": 1,
    "nice": 1,
    "minor": 1,
}


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
@dataclass
class SalvageReport:
    """这一次"入参清洗"都动了什么（可审计，写进 runs.payload）。"""

    aliased_items: list[str] = field(default_factory=list)
    unknown_fields: list[str] = field(default_factory=list)
    dropped_items: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def warnings(self) -> list[str]:
        out: list[str] = []
        if self.aliased_items:
            out.append(
                "模型用了同义字段名，已归一：" + "、".join(self.aliased_items)
            )
        if self.unknown_fields:
            out.append(
                "模型返回了契约之外的字段，已忽略："
                + "、".join(sorted(self.unknown_fields))
            )
        if self.dropped_items:
            out.append(
                "以下条目未通过校验，已丢弃："
                + "、".join(
                    f"{item['field']}（{item['reason']}）"
                    for item in self.dropped_items
                )
            )
        out.extend(self.notes)
        return out


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def nested_model(annotation: Any) -> type[BaseModel] | None:
    """从 ``list[X]`` / ``X | None`` 这类注解里取出嵌套的 BaseModel。"""

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    for arg in get_args(annotation):
        found = nested_model(arg)
        if found is not None:
            return found
    return None


def _first_issue_text(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "invalid_item"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "invalid"))
    return f"{location}: {message}" if location else message


def _apply_alias_map(
    item: dict[str, Any],
    mapping: dict[str, tuple[str, ...]],
    path: str,
    report: SalvageReport,
) -> dict[str, Any]:
    """把同义键的值搬到契约键上（契约键已有有效值时不动）。"""

    if not isinstance(item, dict):
        return item
    result = dict(item)
    prefix = f"{path}." if path else ""
    for canonical, aliases in mapping.items():
        if result.get(canonical) not in (None, ""):
            continue
        for alias in aliases:
            if result.get(alias) in (None, ""):
                continue
            result[canonical] = result[alias]
            report.aliased_items.append(f"{prefix}{alias} → {prefix}{canonical}")
            break
    return result


def apply_aliases(
    data: dict[str, Any],
    top_aliases: dict[str, tuple[str, ...]],
    item_aliases: dict[str, dict[str, tuple[str, ...]]],
    report: SalvageReport,
) -> dict[str, Any]:
    """顶层 + 列表 item 的别名归一（返回副本，不改入参）。"""

    if not isinstance(data, dict):
        return data
    result = _apply_alias_map(data, top_aliases, "", report)
    for field_name, mapping in item_aliases.items():
        items = result.get(field_name)
        if not isinstance(items, list):
            continue
        result[field_name] = [
            _apply_alias_map(item, mapping, f"{field_name}[{index}]", report)
            for index, item in enumerate(items)
        ]
    return result


def strip_unknown_fields(
    raw: Any, model: type[BaseModel], *, path: str = ""
) -> tuple[Any, list[str]]:
    """按模型字段表剔除契约之外的键（递归，含嵌套模型与列表）。

    模型多返回一个 ``missing`` 不会让整单失败，但也不是静默丢弃：
    返回的路径会进 warnings 并随 ``runs.payload`` 落库。
    """

    if isinstance(raw, list):
        cleaned_items: list[Any] = []
        dropped: list[str] = []
        for index, item in enumerate(raw):
            item_cleaned, item_dropped = strip_unknown_fields(
                item, model, path=f"{path}[{index}]"
            )
            cleaned_items.append(item_cleaned)
            dropped.extend(item_dropped)
        return cleaned_items, dropped
    if not isinstance(raw, dict):
        return raw, []
    allowed = set(model.model_fields)
    cleaned: dict[str, Any] = {}
    dropped: list[str] = []
    for key, value in raw.items():
        child_path = f"{path}.{key}" if path else str(key)
        if key not in allowed:
            dropped.append(child_path)
            continue
        nested = nested_model(model.model_fields[key].annotation)
        if nested is None:
            cleaned[key] = value
        else:
            cleaned[key], child_dropped = strip_unknown_fields(
                value, nested, path=child_path
            )
            dropped.extend(child_dropped)
    return cleaned, dropped


# ---------------------------------------------------------------------------
# 逐条校验（单条失败只丢该条）
# ---------------------------------------------------------------------------
def _prepared_item(
    raw_item: Any, item_model: type[BaseModel], item_path: str
) -> tuple[Any, list[dict[str, str]]]:
    """先把该条里的嵌套列表也逐条清洗（如 experiences[].highlights[]）。"""

    if not isinstance(raw_item, dict):
        return raw_item, []
    prepared = dict(raw_item)
    issues: list[dict[str, str]] = []
    for field_name, field_info in item_model.model_fields.items():
        if field_name not in prepared:
            continue
        nested = nested_model(field_info.annotation)
        if nested is None:
            continue
        cleaned, nested_issues = salvage_list_field(
            prepared[field_name], nested, f"{item_path}.{field_name}"
        )
        prepared[field_name] = cleaned
        issues.extend(nested_issues)
    return prepared, issues


def salvage_list_field(
    value: Any, item_model: type[BaseModel], path: str
) -> tuple[Any, list[dict[str, str]]]:
    """逐条校验列表；单条失败只丢该条，其余保留。"""

    if not isinstance(value, list):
        return value, []
    kept: list[Any] = []
    issues: list[dict[str, str]] = []
    for index, raw_item in enumerate(value):
        item_path = f"{path}[{index}]"
        prepared, nested_issues = _prepared_item(raw_item, item_model, item_path)
        issues.extend(nested_issues)
        if not isinstance(prepared, dict):
            issues.append({"field": item_path, "reason": "item_not_object"})
            continue
        try:
            validated = item_model.model_validate(prepared)
        except ValidationError as exc:
            issues.append({"field": item_path, "reason": _first_issue_text(exc)})
            continue
        kept.append(validated.model_dump())
    return kept, issues


def _salvage_lists(
    data: dict[str, Any], list_models: dict[str, type[BaseModel]]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    for field_name, item_model in list_models.items():
        if field_name not in data:
            continue
        data[field_name], field_issues = salvage_list_field(
            data[field_name], item_model, field_name
        )
        issues.extend(field_issues)
    return data, issues


def _salvage_string_lists(
    data: dict[str, Any], spec: dict[str, int]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    for field_name, max_len in spec.items():
        items = data.get(field_name)
        if not isinstance(items, list):
            continue
        kept: list[str] = []
        for index, item in enumerate(items):
            if not isinstance(item, str):
                issues.append(
                    {"field": f"{field_name}[{index}]", "reason": "item_not_string"}
                )
                continue
            if len(item) > max_len:
                issues.append(
                    {"field": f"{field_name}[{index}]", "reason": "item_too_long"}
                )
                continue
            kept.append(item)
        data[field_name] = kept
    return data, issues


# ---------------------------------------------------------------------------
# 契约字段兜底（缺 id/kind/weight 这类"位置信息"由服务端补，不必丢条）
# ---------------------------------------------------------------------------
def _prepare_hard_requirements(
    data: dict[str, Any], report: SalvageReport
) -> dict[str, Any]:
    items = data.get("hard_requirements")
    if not isinstance(items, list):
        return data
    prepared: list[Any] = []
    for index, item in enumerate(items):
        if isinstance(item, dict):
            item = dict(item)
            if not item.get("id"):
                item["id"] = f"hr_{index + 1}"
                report.notes.append(
                    f"hard_requirements[{index}].id 缺失，已补 {item['id']}"
                )
            if item.get("kind") in (None, ""):
                item["kind"] = "other"
                report.notes.append(
                    f"hard_requirements[{index}].kind 缺失，已按 other 处理"
                )
        prepared.append(item)
    data["hard_requirements"] = prepared
    return data


def _normalize_keyword_weights(
    data: dict[str, Any], report: SalvageReport
) -> dict[str, Any]:
    items = data.get("keywords")
    if not isinstance(items, list):
        return data
    prepared: list[Any] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            prepared.append(item)
            continue
        item = dict(item)
        raw_weight = item.get("weight")
        weight: int | None = None
        if isinstance(raw_weight, bool):
            weight = None
        elif isinstance(raw_weight, int):
            weight = raw_weight
        elif isinstance(raw_weight, float):
            weight = int(round(raw_weight))
        elif isinstance(raw_weight, str):
            text = raw_weight.strip().lower()
            if text.isdigit():
                weight = int(text)
            elif text in _WEIGHT_WORDS:
                weight = _WEIGHT_WORDS[text]
        if weight is None and raw_weight in (None, ""):
            weight = 1
            report.notes.append(f"keywords[{index}].weight 缺失，已按 1 处理")
        if weight is None:
            # 完全认不出的权重（如 "A"）交给逐条校验丢弃该条
            prepared.append(item)
            continue
        clamped = max(1, min(3, weight))
        if raw_weight not in (None, "") and clamped != raw_weight:
            report.notes.append(
                f"keywords[{index}].weight: {raw_weight!r} → {clamped}"
            )
        item["weight"] = clamped
        prepared.append(item)
    data["keywords"] = prepared
    return data


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def salvage_jd_extraction(raw: Any) -> tuple[Any, SalvageReport]:
    """JD 抽取结果清洗：别名 → 剔除未知键 → 兜底 id/kind/weight → 逐条校验。"""

    report = SalvageReport()
    if not isinstance(raw, dict):
        return raw, report
    data = copy.deepcopy(raw)
    data = apply_aliases(data, JD_TOP_ALIASES, JD_ITEM_ALIASES, report)
    data, report.unknown_fields = strip_unknown_fields(data, JDExtraction)
    if "keywords" not in data:
        # keywords 是契约必填；模型整段漏掉时补空数组（关键词分项走 R-KW-4 中性分），不整单失败
        data["keywords"] = []
        report.notes.append("keywords 整段缺失，已按空数组处理")
    data = _prepare_hard_requirements(data, report)
    data = _normalize_keyword_weights(data, report)
    data, report.dropped_items = _salvage_lists(data, JD_LIST_MODELS)
    return data, report


def salvage_resume_extraction(raw: Any) -> tuple[Any, SalvageReport]:
    """简历抽取结果清洗（同一套原则）。"""

    report = SalvageReport()
    if not isinstance(raw, dict):
        return raw, report
    data = copy.deepcopy(raw)
    data = apply_aliases(data, RESUME_TOP_ALIASES, RESUME_ITEM_ALIASES, report)
    data, report.unknown_fields = strip_unknown_fields(data, ResumeExtraction)
    data, report.dropped_items = _salvage_lists(data, RESUME_LIST_MODELS)
    data, string_issues = _salvage_string_lists(data, RESUME_STRING_LISTS)
    report.dropped_items.extend(string_issues)
    return data, report
