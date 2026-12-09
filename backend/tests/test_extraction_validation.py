"""抽取校验与重试的单测（contract §4.2 / §4.4）。"""

from __future__ import annotations

from copy import deepcopy

import pytest

from jobfit_api.extract_schemas import ResumeExtraction
from jobfit_api.llm.base import LLMError
from jobfit_api.services.extraction import (
    ExtractionInvalidJSON,
    ExtractionUnavailable,
    ExtractionValidationError,
    build_jd_payload,
    extract_jd,
    normalize_jd_enums,
    normalize_resume_enums,
    recompute_years_experience,
    validate_jd_extraction,
    validate_resume_extraction,
)
from tests.data import JD_EXTRACTION, JD_TEXT, RESUME_EXTRACTION, RESUME_TEXT
from tests.fakes import FakeLLM


def _bad_extraction() -> dict:
    bad = deepcopy(JD_EXTRACTION)
    bad["must_skills"][0]["quote"] = "这句话在 JD 原文里不存在"
    return bad


def test_quote_must_be_verbatim_substring() -> None:
    with pytest.raises(ExtractionValidationError) as excinfo:
        validate_jd_extraction(_bad_extraction(), JD_TEXT)

    assert excinfo.value.issues[0] == {
        "field": "must_skills[0].quote",
        "issue": "quote_not_substring",
    }


def test_extra_fields_are_ignored_and_recorded() -> None:
    """t11：模型多返回契约外的键（真实 deepseek 会返回 missing）→ 忽略 + 记录，不报错。"""

    raw = deepcopy(JD_EXTRACTION)
    raw["missing"] = ["education"]
    raw["reasoning"] = "模型的自言自语"
    raw["must_skills"][0]["confidence"] = 0.9

    result = validate_jd_extraction(raw, JD_TEXT)

    assert result.extraction.title == "AI Agent 研发工程师"
    assert "missing" not in result.extraction.model_dump()
    assert sorted(result.dropped_fields) == [
        "missing",
        "must_skills[0].confidence",
        "reasoning",
    ]
    assert any("契约之外的字段" in warning for warning in result.warnings)


def test_resume_extra_fields_are_ignored_and_recorded() -> None:
    raw = deepcopy(RESUME_EXTRACTION)
    raw["missing"] = ["languages"]
    raw["skills"][0]["source"] = "llm"

    result = validate_resume_extraction(raw, RESUME_TEXT)

    assert result.extraction.name == "梅兴（去标识化画像）"
    assert "missing" not in result.extraction.model_dump()
    assert sorted(result.dropped_fields) == ["missing", "skills[0].source"]


def test_payload_lists_allowed_fields_and_hints() -> None:
    payload = build_jd_payload(JD_TEXT)

    assert "education_min" in payload["allowed_fields"]
    assert "missing" not in payload["allowed_fields"]
    assert payload["schema_hints"]["quote"]
    assert payload["enum_values"]["education_min"][0] == "none"


# ---------------------------------------------------------------------------
# t12：逐条容错（别名归一 + 单条失败只丢该条 + 整单不可用才失败）
# ---------------------------------------------------------------------------
def test_skill_item_alias_is_normalized() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["must_skills"] = [
        {"skill": "Python", "quote": "熟练掌握 Python"},
        {"text": "LangGraph", "quote": "熟悉 LangChain / LangGraph 等 Agent 框架"},
    ]

    result = validate_jd_extraction(raw, JD_TEXT)

    assert [item.name for item in result.extraction.must_skills] == [
        "Python",
        "LangGraph",
    ]
    assert "must_skills[0].skill → must_skills[0].name" in result.aliased_items


def test_invalid_item_is_dropped_not_fatal() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["must_skills"] = [
        {"name": "Python", "quote": "熟练掌握 Python"},
        {"foo": "bar"},
    ]

    result = validate_jd_extraction(raw, JD_TEXT)

    assert [item.name for item in result.extraction.must_skills] == ["Python"]
    assert result.dropped_items[0]["field"] == "must_skills[1]"
    assert any("已丢弃" in warning for warning in result.warnings)


def test_all_items_invalid_is_fatal() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["must_skills"] = [{"foo": "bar"}]
    raw["nice_skills"] = []
    raw["hard_requirements"] = [{}]

    with pytest.raises(ExtractionValidationError) as excinfo:
        validate_jd_extraction(raw, JD_TEXT)

    assert "整单不可用" in excinfo.value.issues[0]["issue"]


def test_hard_requirement_missing_id_and_kind_gets_defaults() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["hard_requirements"] = [
        {"text": "3 年以上后端或算法工程经验", "quote": "3 年以上后端或算法工程经验"}
    ]

    result = validate_jd_extraction(raw, JD_TEXT)

    requirement = result.extraction.hard_requirements[0]
    assert requirement.id == "hr_1"
    assert requirement.kind == "other"
    assert any("id 缺失" in warning for warning in result.warnings)


def test_keyword_weight_words_are_coerced() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["keywords"] = [
        {"term": "Agent", "weight": "high"},
        {"term": "RAG", "weight": 2},
        {"term": "LangGraph", "weight": "low"},
    ]

    result = validate_jd_extraction(raw, JD_TEXT)

    assert [keyword.weight for keyword in result.extraction.keywords] == [3, 2, 1]


def test_resume_item_alias_and_bad_highlight_dropped() -> None:
    raw = deepcopy(RESUME_EXTRACTION)
    raw["skills"] = [
        {"skill": "Python", "quote": "Python 3.10+（类型注解、TypedDict 管状态）"}
    ]
    raw["experiences"][0]["highlights"] = [
        {
            "text": "正常条目",
            "quote": "搭建 text2sql Agent：自然语言 → SQL → 执行 → 图表，面向 12 张表的电商库",
        },
        {"broken": True},
    ]

    result = validate_resume_extraction(raw, RESUME_TEXT)

    assert result.extraction.skills[0].name == "Python"
    assert len(result.extraction.experiences[0].highlights) == 1
    assert result.dropped_items[0]["field"] == "experiences[0].highlights[1]"


def test_wrong_type_is_rejected_by_strict_mode() -> None:
    bad = deepcopy(JD_EXTRACTION)
    bad["years_min"] = "3"

    with pytest.raises(ExtractionValidationError) as excinfo:
        validate_jd_extraction(bad, JD_TEXT)

    assert any(issue["field"] == "years_min" for issue in excinfo.value.issues)


def test_keywords_absent_from_raw_text_are_dropped() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["keywords"] = list(raw["keywords"][:2]) + [{"term": "Kubernetes", "weight": 1}]

    result = validate_jd_extraction(raw, JD_TEXT)

    assert result.dropped_keywords == ["Kubernetes"]
    assert all(keyword.term != "Kubernetes" for keyword in result.extraction.keywords)
    assert any("关键词不在 JD 原文中" in warning for warning in result.warnings)


def test_years_max_below_years_min_is_nulled() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["years_max"] = 1.0

    result = validate_jd_extraction(raw, JD_TEXT)

    assert result.extraction.years_max is None
    assert any("years_max" in warning for warning in result.warnings)


def test_duplicate_must_skills_are_deduped() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["must_skills"] = list(raw["must_skills"]) + [
        {"name": "python", "quote": "熟练掌握 Python"}
    ]

    result = validate_jd_extraction(raw, JD_TEXT)

    assert len(result.extraction.must_skills) == 3
    assert any("重复项" in warning for warning in result.warnings)


def test_placeholder_company_becomes_null() -> None:
    raw = deepcopy(JD_EXTRACTION)
    raw["company"] = "未提及"

    result = validate_jd_extraction(raw, JD_TEXT)

    assert result.extraction.company is None


def test_extract_jd_retries_once_with_validation_feedback() -> None:
    llm = FakeLLM(script=[_bad_extraction(), deepcopy(JD_EXTRACTION)])

    result = extract_jd(llm, JD_TEXT)

    assert result.attempts == 2
    assert result.model == "fake-deepseek-chat"
    assert len(llm.calls) == 2
    assert llm.calls[0]["payload"]["task"] == "extract_jd"
    assert "validation_errors" not in llm.calls[0]["payload"]
    assert llm.calls[1]["payload"]["validation_errors"][0]["issue"] == (
        "quote_not_substring"
    )


def test_extract_jd_gives_up_after_two_invalid_attempts() -> None:
    llm = FakeLLM(script=[_bad_extraction(), _bad_extraction()])

    with pytest.raises(ExtractionInvalidJSON) as excinfo:
        extract_jd(llm, JD_TEXT)

    assert excinfo.value.attempts == 2
    assert excinfo.value.issues[0]["issue"] == "quote_not_substring"
    assert len(llm.calls) == 2


def test_extract_jd_wraps_model_failure() -> None:
    llm = FakeLLM(script=[LLMError("rate limited")])

    with pytest.raises(ExtractionUnavailable) as excinfo:
        extract_jd(llm, JD_TEXT)

    assert "rate limited" in str(excinfo.value)


def test_resume_internship_years_are_halved() -> None:
    extraction = ResumeExtraction.model_validate(RESUME_EXTRACTION)

    years, warnings = recompute_years_experience(extraction.experiences)

    # 2024-06 → 2025-02 = 8 个月，实习 ×0.5 = 4 个月 → 0.3 年
    assert years == 0.3
    assert warnings == []


def test_resume_server_years_override_model_value() -> None:
    result = validate_resume_extraction(deepcopy(RESUME_EXTRACTION), RESUME_TEXT)

    assert result.extraction.years_experience == 0.3
    assert any("服务端重算为准" in warning for warning in result.warnings)


def test_resume_quote_not_substring_is_rejected() -> None:
    bad = deepcopy(RESUME_EXTRACTION)
    bad["projects"][0]["quote"] = "简历里没有这段项目描述"

    with pytest.raises(ExtractionValidationError) as excinfo:
        validate_resume_extraction(bad, RESUME_TEXT)

    assert excinfo.value.issues[0]["issue"] == "quote_not_substring"


# ---------------------------------------------------------------------------
# t10 P0：枚举归一化（契约只有 6 个英文值；真实模型会输出中文）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("本科", "bachelor"),
        ("本科及以上", "bachelor"),
        ("学士", "bachelor"),
        ("硕士研究生", "master"),
        ("研究生", "master"),
        ("博士", "phd"),
        ("大专", "associate"),
        ("专科", "associate"),
        ("不限", "none"),
        ("未提及", "unknown"),
        ("bachelor", "bachelor"),
        ("看情况", "unknown"),
        (None, "unknown"),
    ],
)
def test_education_enum_is_normalized(raw_value, expected) -> None:
    data, _notes = normalize_jd_enums({"education_min": raw_value})
    assert data["education_min"] == expected


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("高级", "senior"),
        ("资深", "senior"),
        ("中级", "mid"),
        ("应届", "junior"),
        ("实习生", "intern"),
        ("不限", "unknown"),
        ("senior", "senior"),
    ],
)
def test_seniority_enum_is_normalized(raw_value, expected) -> None:
    data, _notes = normalize_jd_enums({"seniority": raw_value})
    assert data["seniority"] == expected


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("全职", "full_time"),
        ("兼职", "part_time"),
        ("外包", "contract"),
        ("实习", "intern"),
        ("full_time", "full_time"),
        ("不限", "unknown"),
    ],
)
def test_employment_enum_is_normalized(raw_value, expected) -> None:
    data, _notes = normalize_jd_enums({"employment_type": raw_value})
    assert data["employment_type"] == expected


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("中文", "zh"),
        ("英语", "en"),
        ("zh", "zh"),
        ("English", "en"),
        ("法语", "unknown"),
    ],
)
def test_language_enum_is_normalized(raw_value, expected) -> None:
    data, _notes = normalize_jd_enums({"language": raw_value})
    assert data["language"] == expected


@pytest.mark.parametrize(
    ("raw_kind", "expected"),
    [
        ("年限", "years"),
        ("学历", "education"),
        ("证书", "certificate"),
        ("语言", "language"),
        ("地点", "location"),
        ("签证", "work_auth"),
        ("其他", "other"),
        ("weird", "other"),
    ],
)
def test_hard_requirement_kind_is_normalized(raw_kind, expected) -> None:
    raw = {
        "hard_requirements": [
            {"id": "hr_1", "text": "门槛", "kind": raw_kind, "quote": "门槛引用文本"}
        ]
    }
    data, _notes = normalize_jd_enums(raw)
    assert data["hard_requirements"][0]["kind"] == expected


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [("本科", "bachelor"), ("大专", "associate"), ("看情况", "unknown")],
)
def test_resume_education_enum_is_normalized(raw_value, expected) -> None:
    data, notes = normalize_resume_enums({"highest_education": raw_value})
    assert data["highest_education"] == expected
    assert notes  # 有改写就要留痕（写进 warnings）


def test_resume_education_normalized_end_to_end() -> None:
    raw = deepcopy(RESUME_EXTRACTION)
    raw["highest_education"] = "本科"

    result = validate_resume_extraction(raw, RESUME_TEXT)

    assert result.extraction.highest_education == "bachelor"
    assert any("highest_education" in warning for warning in result.warnings)


def test_retry_payload_carries_enum_values_and_validation_errors() -> None:
    """重试时 payload 里既有 schema 错误文本，也有每个字段的合法枚举值。"""

    bad = deepcopy(JD_EXTRACTION)
    bad["years_min"] = "三年"  # 类型错误，归一化救不了 → 必然重试
    llm = FakeLLM(script=[bad, deepcopy(JD_EXTRACTION)])

    result = extract_jd(llm, JD_TEXT)

    assert result.attempts == 2
    first_payload = llm.calls[0]["payload"]
    retry_payload = llm.calls[1]["payload"]

    # 首次调用就带上枚举清单
    assert first_payload["enum_values"]["education_min"] == [
        "none",
        "associate",
        "bachelor",
        "master",
        "phd",
        "unknown",
    ]
    assert first_payload["enum_values"]["hard_requirements[].kind"][0] == "years"
    # 结构约束（数量/长度/引文规则）也从第一次调用就给模型
    assert "3..20" in first_payload["schema_hints"]["keywords"]
    # 重试仍然带上，并额外回灌校验错误 + 点名"只取英文枚举值"
    assert retry_payload["enum_values"] == first_payload["enum_values"]
    assert retry_payload["allowed_fields"] == first_payload["allowed_fields"]
    assert retry_payload["validation_errors"][0]["field"] == "years_min"
    assert "enum_values" in retry_payload["instructions"]
    assert retry_payload["instructions"] != first_payload["instructions"]
