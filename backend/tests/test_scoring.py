"""评分规则单测（rubric-v1.1.0）：权重、阈值、封顶、同义词、证据、确定性。

这些用例不经过 HTTP，直接验证规则引擎本身，便于把「算分」和「接口」分开定位问题。
"""

from __future__ import annotations

import unicodedata
from dataclasses import replace

import pytest

from jobfit_api.extract_schemas import JDExtractionStored, ResumeExtraction
from jobfit_api.services.scoring import (
    CORE_DIMENSIONS,
    DIMENSIONS,
    WEIGHTS,
    _apply_caps,
    _judge_hard_requirement,
    _verdict,
    canonical_skill,
    detect_domain,
    required_dimensions,
    reverify_result,
    score_match,
    verify_evidence,
)
from tests.data import (
    CJK_JD_EXTRACTION,
    CJK_JD_TEXT,
    CJK_RESUME_EXTRACTION,
    CJK_RESUME_TEXT,
    JD_EXTRACTION,
    JD_TEXT,
    RESUME_EXTRACTION,
    RESUME_TEXT,
    STRONG_RESUME_EXTRACTION,
    STRONG_RESUME_TEXT,
)


def _jd() -> JDExtractionStored:
    return JDExtractionStored.model_validate(JD_EXTRACTION)


def _resume(raw: dict | None = None) -> ResumeExtraction:
    return ResumeExtraction.model_validate(raw or RESUME_EXTRACTION)


def _uniform_subscores(score: float) -> dict:
    return {
        key: {"weight": WEIGHTS[key], "score": score, "raw": {}}
        for key in DIMENSIONS
    }


def test_weights_are_contract_fixed() -> None:
    assert set(WEIGHTS) == set(DIMENSIONS)
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9
    assert WEIGHTS["skills"] == 0.35
    assert WEIGHTS["experience"] == 0.25
    assert WEIGHTS["keywords"] == 0.15
    assert WEIGHTS["hard_requirements"] == 0.20
    assert WEIGHTS["bonus"] == 0.05
    assert CORE_DIMENSIONS == ("skills", "experience", "keywords", "hard_requirements")


@pytest.mark.parametrize(
    ("total", "hard_fail", "expected"),
    [
        (75.0, 0, "match"),
        (74.9, 0, "partial"),
        (55.0, 0, "partial"),
        (54.9, 0, "mismatch"),
        (55.0, 1, "partial"),
        (88.0, 1, "partial"),  # 有 fail 一律不得 match（rubric §3）
        (30.0, 1, "mismatch"),
    ],
)
def test_verdict_thresholds(total: float, hard_fail: int, expected: str) -> None:
    assert _verdict(total, hard_fail) == expected


def test_hard_fail_caps_total_at_55() -> None:
    gaps: list[dict] = []
    total, verdict, raw_total = _apply_caps(_uniform_subscores(90.0), 1, gaps)
    assert raw_total == 90.0  # 封顶在加权求和之后（rubric §3.2）
    assert total == 55.0
    assert verdict == "partial"


def test_two_insufficient_dimensions_cap_total_at_65() -> None:
    subscores = _uniform_subscores(90.0)
    subscores["skills"]["raw"] = {"insufficient_data": True}
    subscores["keywords"]["raw"] = {"insufficient_data": True}
    gaps: list[dict] = []

    total, verdict, _raw_total = _apply_caps(subscores, 0, gaps)

    assert total == 65.0
    assert verdict == "partial"
    assert any(gap["severity"] == "high" for gap in gaps)
    assert any("输入信息不足" in gap["note"] for gap in gaps)


@pytest.mark.parametrize(
    ("name", "canonical"),
    [
        ("Lang Graph", "langgraph"),
        ("JS", "javascript"),
        ("Postgres", "postgresql"),
        ("大模型", "llm"),
        ("智能体", "agent"),
        ("检索增强", "rag"),
        ("Next.js", "nextjs"),
    ],
)
def test_canonical_skill_synonyms(name: str, canonical: str) -> None:
    assert canonical_skill(name) == canonical


def test_detect_domain_ignores_negated_lines() -> None:
    # 简历里写了「未使用 Java / Spring」，不能被判成后端域（rubric §6）
    assert detect_domain(RESUME_TEXT) == "ai_agent"
    assert detect_domain(STRONG_RESUME_TEXT) == "ai_agent"


def test_weak_resume_partial_skill_hits_and_hard_fail() -> None:
    result = score_match(_jd(), JD_TEXT, _resume(), RESUME_TEXT)
    raw = result.subscores["skills"]["raw"]

    assert raw["must_total"] == 3
    assert raw["weak_hits"] >= 1  # 只出现在技能清单里的技能按 0.5 计（R-SKILL-1）
    assert 2.0 <= raw["must_hit"] < 3.0

    assert result.subscores["hard_requirements"]["raw"]["fail"] >= 1
    assert result.hard_fail >= 1
    assert result.total_score <= 55.0
    assert result.verdict != "match"
    assert result.gaps[0]["severity"] == "blocker"


def test_strong_resume_scores_match() -> None:
    result = score_match(
        _jd(), JD_TEXT, _resume(STRONG_RESUME_EXTRACTION), STRONG_RESUME_TEXT
    )
    assert result.subscores["hard_requirements"]["raw"]["fail"] == 0
    assert result.total_score >= 75.0
    assert result.verdict == "match"
    assert result.verification["evidence_complete"] is True


@pytest.mark.parametrize(
    ("resume_raw", "resume_text"),
    [
        (RESUME_EXTRACTION, RESUME_TEXT),
        (STRONG_RESUME_EXTRACTION, STRONG_RESUME_TEXT),
    ],
)
def test_every_evidence_quote_is_verbatim(resume_raw: dict, resume_text: str) -> None:
    result = score_match(_jd(), JD_TEXT, _resume(resume_raw), resume_text)

    assert result.evidence
    assert result.verification["checked_quotes"] >= len(result.evidence)
    assert result.verification["dropped_unverified"] == 0
    for item in result.evidence:
        assert item["verified"] is True
        assert item["jd_quote"] in JD_TEXT
        assert item["resume_quote"] in resume_text
        assert item["jd_span"] is not None and item["resume_span"] is not None
        start = JD_TEXT.index(item["jd_quote"])
        assert item["jd_span"] == [start, start + len(item["jd_quote"])]
        assert len(item["claim"]) >= 10
        assert item["id"].startswith("ev_")


def test_score_is_deterministic_for_identical_input() -> None:
    jd, resume = _jd(), _resume()
    first = score_match(jd, JD_TEXT, resume, RESUME_TEXT)
    second = score_match(jd, JD_TEXT, resume, RESUME_TEXT)

    assert first.total_score == second.total_score
    assert first.subscores == second.subscores
    assert first.evidence == second.evidence
    assert first.gaps == second.gaps
    assert first.verification == second.verification


def test_bonus_without_score_is_not_required_to_have_evidence() -> None:
    """captain 裁定（2026-12-08）：bonus 命中 0 条、得分 0.0 → 没有声称，不需要证据。"""

    result = score_match(_jd(), JD_TEXT, _resume(), RESUME_TEXT)

    assert result.subscores["bonus"]["raw"]["hits"] == 0
    assert result.subscores["bonus"]["score"] == 0.0
    assert "bonus" not in result.verification["dimensions_without_evidence"]
    assert result.verification["evidence_complete"] is True


def test_bonus_with_score_still_requires_verified_evidence() -> None:
    """一旦 bonus 有得分，就必须有可校验证据，否则 evidence_complete=False（→ 422）。"""

    result = score_match(_jd(), JD_TEXT, _resume(), RESUME_TEXT)
    subscores = {
        **result.subscores,
        "bonus": {
            "weight": 0.05,
            "score": 100.0,
            "raw": {"hits": 1, "total_bonus_items": 1},
        },
    }

    required = required_dimensions(subscores)
    assert "bonus" in required
    assert required[:4] == CORE_DIMENSIONS

    _kept, _rejected, verification = verify_evidence(
        result.evidence, JD_TEXT, RESUME_TEXT, required=required
    )
    assert verification["dimensions_without_evidence"] == ["bonus"]
    assert verification["evidence_complete"] is False


def test_reverify_result_drops_forged_quote_marked_verified() -> None:
    """P0 回归：上游把伪造引文标成 verified=true，落库闸门仍必须作废它。"""

    original = score_match(
        _jd(), JD_TEXT, _resume(STRONG_RESUME_EXTRACTION), STRONG_RESUME_TEXT
    )
    assert len(original.evidence) >= 2

    forged = dict(original.evidence[0])
    forged["jd_quote"] = "这句 JD 原文里并不存在"
    forged["jd_span"] = None
    forged["resume_span"] = None
    forged["verified"] = True  # 上游谎报
    tampered = replace(original, evidence=[forged, *original.evidence[1:]])

    repaired = reverify_result(tampered, JD_TEXT, STRONG_RESUME_TEXT)

    assert "这句 JD 原文里并不存在" not in [item["jd_quote"] for item in repaired.evidence]
    assert all(item["verified"] is True for item in repaired.evidence)
    assert repaired.verification["dropped_unverified"] >= 1
    for item in repaired.evidence:
        start, end = item["jd_span"]
        assert JD_TEXT[start:end] == item["jd_quote"]


def test_verify_evidence_normalizes_nfc_and_fills_missing_span() -> None:
    jd_text = unicodedata.normalize(
        "NFC", "岗位要求：café 架构设计经验，负责 Agent 编排与 RAG 检索。"
    )
    resume_text = "我在 café 架构团队做过 Agent 编排与 RAG 检索。"

    evidence = [
        {
            "id": "ev_01",
            "dimension": "skills",
            "claim": "JD 要求 café 架构经验，简历同名经历支持 must_hit 判断",
            "jd_quote": unicodedata.normalize("NFD", "café 架构"),
            "resume_quote": "Agent 编排与 RAG 检索",
            "jd_span": None,
            "resume_span": None,
            "verified": False,
        }
    ]

    kept, rejected, verification = verify_evidence(
        evidence, jd_text, resume_text, required=("skills",)
    )

    assert rejected == []
    assert len(kept) == 1
    item = kept[0]
    assert item["verified"] is True
    assert item["jd_quote"] == unicodedata.normalize("NFC", "café 架构")
    start, end = item["jd_span"]
    assert jd_text[start:end] == item["jd_quote"]
    assert verification["evidence_complete"] is True


# ---------------------------------------------------------------------------
# t9：中文分词（旧实现把整段中文当一个 token，纯中文 bonus / other 门槛恒判不中）
# ---------------------------------------------------------------------------
def test_cjk_bonus_hits_when_resume_says_paper_or_open_source() -> None:
    """纯中文加分项「有论文或开源项目」必须命中「发表论文 / 维护开源项目」这类写法。"""

    jd = JDExtractionStored.model_validate(CJK_JD_EXTRACTION)
    resume = ResumeExtraction.model_validate(CJK_RESUME_EXTRACTION)

    result = score_match(jd, CJK_JD_TEXT, resume, CJK_RESUME_TEXT)

    assert result.subscores["bonus"]["raw"]["hits"] == 1
    assert result.subscores["bonus"]["score"] == 100.0

    bonus_evidence = [
        item for item in result.evidence if item["dimension"] == "bonus"
    ]
    assert bonus_evidence  # 有得分就必须有证据（required_dimensions 的规则）
    for item in bonus_evidence:
        assert item["verified"] is True
        assert item["jd_quote"] in CJK_JD_TEXT
        assert item["resume_quote"] in CJK_RESUME_TEXT

    # 证据闸门没被放宽：重跑一遍边界校验仍然零丢弃，且 bonus 仍是命中
    repaired = reverify_result(result, CJK_JD_TEXT, CJK_RESUME_TEXT)
    assert repaired.verification["dropped_unverified"] == 0
    assert repaired.subscores["bonus"]["raw"]["hits"] == 1


def test_cjk_other_hard_requirement_is_judged_pass_not_unknown() -> None:
    """纯中文 kind=other 门槛能判 pass（旧实现全 unknown，门槛形同虚设）。"""

    jd = JDExtractionStored.model_validate(CJK_JD_EXTRACTION)
    resume = ResumeExtraction.model_validate(CJK_RESUME_EXTRACTION)

    result = score_match(jd, CJK_JD_TEXT, resume, CJK_RESUME_TEXT)
    hard_raw = result.subscores["hard_requirements"]["raw"]

    assert hard_raw["pass"] == 2  # years 门槛 + 团队协作门槛
    assert hard_raw["unknown"] == 0
    assert hard_raw["fail"] == 0

    judgement = _judge_hard_requirement(
        jd.hard_requirements[1], jd, resume, CJK_RESUME_TEXT
    )
    assert judgement["result"] == "pass"
    assert judgement["resume_quote"] in CJK_RESUME_TEXT


def test_cjk_other_hard_requirement_fails_when_only_negated() -> None:
    """同一门槛在「明确未参与」的简历上判 fail（不是 unknown）——三态都还在。"""

    jd = JDExtractionStored.model_validate(CJK_JD_EXTRACTION)
    requirement = jd.hard_requirements[1]
    resume_text = (
        "某画像\n- 未参与团队协作与沟通，也不做跨部门协作\n- 独立完成模块开发与联调"
    )
    resume = ResumeExtraction.model_validate(
        {
            "name": None,
            "years_experience": None,
            "highest_education": "unknown",
            "skills": [],
            "experiences": [],
            "projects": [],
            "certificates": [],
            "languages": [],
        }
    )

    judgement = _judge_hard_requirement(requirement, jd, resume, resume_text)

    assert judgement["result"] == "fail"
    assert judgement["resume_quote"] in resume_text


# ---------------------------------------------------------------------------
# t13：bonus 命中但取不到逐字引文 → 丢命中 + 重算，绝不生成空引文
# ---------------------------------------------------------------------------
def test_bonus_hit_without_verifiable_quote_is_dropped(monkeypatch) -> None:
    from jobfit_api.services import scoring

    jd = _jd()
    resume = _resume(STRONG_RESUME_EXTRACTION)
    # 强简历本来命中 bonus（论文/开源项目），这里让"定位引文"永远失败
    monkeypatch.setattr(scoring, "_first_occurrence", lambda *a, **k: None)

    block, evidence, dropped = scoring._score_bonus(jd, JD_TEXT, STRONG_RESUME_TEXT)

    assert evidence == []  # 不生成空引文
    assert block["raw"]["hits"] == 0
    assert block["score"] == 0.0  # 命中被丢弃后按 hits/total 重算
    assert len(dropped) == 1
    assert dropped[0]["reason"] == "no_verbatim_quote"
    assert dropped[0]["dimension"] == "bonus"


def test_required_dimensions_skips_bonus_when_jd_has_no_bonus_items() -> None:
    subscores = {
        "skills": {"weight": 0.35, "score": 100.0, "raw": {}},
        "experience": {"weight": 0.25, "score": 100.0, "raw": {}},
        "keywords": {"weight": 0.15, "score": 100.0, "raw": {}},
        "hard_requirements": {"weight": 0.20, "score": 100.0, "raw": {}},
        "bonus": {"weight": 0.05, "score": 100.0, "raw": {"hits": 0, "total_bonus_items": 0}},
    }

    # JD 写了加分项：bonus 有分就必须有证据
    assert "bonus" in required_dimensions(subscores)
    # JD 没写加分项（R-BONUS-3 给中性 100）：没有任何条目可声称，不要求证据
    assert "bonus" not in required_dimensions(subscores, bonus_claimable=False)
