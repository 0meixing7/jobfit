"""POST /api/v1/matches 的契约、评分规则与失败路径（contract §3.10 / §5，rubric §2–§4）。"""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select

from jobfit_api.models import MatchRow, RunRow
from jobfit_api.services import matching
from tests.contract_spec import (
    EVIDENCE_KEYS,
    GAP_KEYS,
    MATCH_KEYS,
    MATCH_LIST_KEYS,
    MATCH_SUMMARY_KEYS,
    SUBSCORE_BLOCK_KEYS,
    SUBSCORE_KEYS,
    VERIFICATION_KEYS,
)
from tests.data import (
    JD_EXTRACTION,
    seed_jd,
    seed_match,
    seed_strong_resume,
    seed_weak_resume,
)

MATCH_URL = "/api/v1/matches"


def test_post_match_returns_contract_shape_and_verified_evidence(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    response = client.post(
        MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert set(body) == MATCH_KEYS
    assert body["jd_id"] == jd.id
    assert body["resume_id"] == resume.id
    assert body["rerun_of"] is None
    assert body["run_id"] == response.headers["X-Request-Id"]  # run.id == X-Request-Id
    assert body["rubric_version"] == "rubric-v1.1.0"
    assert body["prompt_version"] == "match-v1.0.0"
    assert body["input_hash"].startswith("sha256:")
    assert body["verdict"] == "match"
    assert body["total_score"] >= 75.0

    # 5 个分项键固定，且总分能由分项复算（rubric §1 / §5）
    assert set(body["subscores"]) == SUBSCORE_KEYS
    weighted = 0.0
    for block in body["subscores"].values():
        assert set(block) == SUBSCORE_BLOCK_KEYS
        assert 0.0 <= block["score"] <= 100.0
        weighted += block["weight"] * block["score"]
    assert body["total_score"] == round(weighted, 1)
    assert abs(sum(block["weight"] for block in body["subscores"].values()) - 1.0) < 1e-9

    # 证据：字段齐全、逐字子串、span 与引文一致、全部通过校验
    assert body["evidence"]
    for item in body["evidence"]:
        assert set(item) == EVIDENCE_KEYS
        assert item["verified"] is True
        assert item["jd_quote"] in jd.raw_text
        assert item["resume_quote"] in resume.raw_text
        start = jd.raw_text.index(item["jd_quote"])
        assert item["jd_span"] == [start, start + len(item["jd_quote"])]
        start = resume.raw_text.index(item["resume_quote"])
        assert item["resume_span"] == [start, start + len(item["resume_quote"])]
        assert len(item["claim"]) >= 10

    verification = body["verification"]
    assert set(verification) == VERIFICATION_KEYS
    assert verification["evidence_complete"] is True
    assert verification["dimensions_without_evidence"] == []
    assert verification["dropped_unverified"] == 0
    assert verification["checked_quotes"] == verification["verified_quotes"]

    for gap in body["gaps"]:
        assert set(gap) == GAP_KEYS
        assert gap["severity"] in {"blocker", "high", "medium", "low"}


def test_post_match_hard_requirement_fail_caps_total_at_55(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)  # 1.2 年 < JD 要求 3 年 → 硬性 fail

    response = client.post(
        MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["total_score"] <= 55.0  # rubric §3.2 封顶
    assert body["verdict"] != "match"  # 有 fail 不得判 match
    assert body["subscores"]["hard_requirements"]["raw"]["fail"] >= 1
    assert body["gaps"][0]["severity"] == "blocker"  # blocker 置顶
    assert body["gaps"][0]["dimension"] == "hard_requirements"


def test_post_match_rerun_is_deterministic_and_marks_rerun_of(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    first = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    second = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert first.status_code == 201 and second.status_code == 201

    first_body, second_body = first.json(), second.json()
    assert second_body["id"] != first_body["id"]  # 重跑 = 新记录
    assert second_body["rerun_of"] == first_body["id"]
    assert second_body["input_hash"] == first_body["input_hash"]
    assert second_body["total_score"] == first_body["total_score"]  # 规则引擎 0 波动
    assert second_body["subscores"] == first_body["subscores"]


def test_post_match_jd_not_extracted_returns_502(client, session) -> None:
    jd = seed_jd(session, extract_status="pending", extraction=None)
    resume = seed_strong_resume(session)

    response = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert response.status_code == 502, response.text

    error = response.json()["error"]
    assert error["code"] == "EXTRACTION_FAILED"
    assert error["details"][0]["extract_status"] == "pending"


def test_post_match_unknown_jd_returns_404(client, session) -> None:
    resume = seed_strong_resume(session)

    response = client.post(
        MATCH_URL, json={"jd_id": str(uuid4()), "resume_id": resume.id}
    )
    assert response.status_code == 404

    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["message"]  # 不泄漏存在性细节


def test_post_match_cross_user_resume_returns_404(client, session) -> None:
    jd = seed_jd(session)
    other_resume = seed_strong_resume(session, owner_id=str(uuid4()))

    response = client.post(
        MATCH_URL, json={"jd_id": jd.id, "resume_id": other_resume.id}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_post_match_evidence_unverified_returns_422_and_does_not_persist(
    client, session, monkeypatch
) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    real_score_match = matching.score_match

    def broken_score_match(*args, **kwargs):
        result = real_score_match(*args, **kwargs)
        for item in result.evidence:
            if item["dimension"] == "keywords":
                item["jd_quote"] = "这句 JD 原文里并不存在"
                item["jd_span"] = None
        return result

    monkeypatch.setattr(matching, "score_match", broken_score_match)

    response = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert response.status_code == 422, response.text

    error = response.json()["error"]
    assert error["code"] == "EVIDENCE_UNVERIFIED"
    assert error["details"][0]["dimension"] == "keywords"

    session.rollback()
    assert session.execute(select(MatchRow)).scalars().first() is None  # 不落库

    run_row = session.execute(select(RunRow)).scalars().one()
    assert run_row.status == "failed"
    assert run_row.error_code == "EVIDENCE_UNVERIFIED"


def test_post_match_invalid_body_returns_422(client) -> None:
    response = client.post(MATCH_URL, json={"resume_id": str(uuid4())})
    assert response.status_code == 422

    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert any(item["field"] == "jd_id" for item in error["details"])


def test_post_match_unsupported_rubric_version_returns_422(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    response = client.post(
        MATCH_URL,
        json={
            "jd_id": jd.id,
            "resume_id": resume.id,
            "rubric_version": "rubric-v9.9.9",
        },
    )
    assert response.status_code == 422

    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["allowed"] == ["rubric-v1.1.0"]


def test_get_match_detail_matches_creation_payload(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    created = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert created.status_code == 201
    created_body = created.json()

    response = client.get(f"{MATCH_URL}/{created_body['id']}")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == MATCH_KEYS
    assert body["id"] == created_body["id"]
    assert body["run_id"] == created_body["run_id"]
    assert body["subscores"] == created_body["subscores"]
    assert body["evidence"] == created_body["evidence"]
    assert body["verification"] == created_body["verification"]
    assert body["total_score"] == created_body["total_score"]
    assert body["created_at"] == created_body["created_at"]
    # latency_ms 存在 runs 上，详情必须按 run_id 取回（不能凭空给 null）
    assert body["latency_ms"] == created_body["latency_ms"]
    assert body["rerun_of"] is None


def test_get_match_detail_reconstructs_rerun_of(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    first = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    second = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert first.status_code == 201 and second.status_code == 201

    second_detail = client.get(f"{MATCH_URL}/{second.json()['id']}").json()
    assert second_detail["rerun_of"] == first.json()["id"]

    first_detail = client.get(f"{MATCH_URL}/{first.json()['id']}").json()
    assert first_detail["rerun_of"] is None


def test_get_match_unknown_returns_404(client) -> None:
    response = client.get(f"{MATCH_URL}/{uuid4()}")
    assert response.status_code == 404

    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["message"]


# ---------------------------------------------------------------------------
# t13：bonus 零证据不再拖垮整单；核心分项零证据仍然拦
# ---------------------------------------------------------------------------
def test_post_match_without_bonus_items_returns_201(client, session) -> None:
    """JD 没写加分项（R-BONUS-3 给中性 100）时，不能因为「bonus 零证据」整单 422。"""

    extraction = deepcopy(JD_EXTRACTION)
    extraction["bonus_items"] = []
    jd = seed_jd(session, extraction=extraction)
    resume = seed_strong_resume(session)

    response = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["subscores"]["bonus"]["score"] == 100.0
    assert body["subscores"]["bonus"]["raw"]["total_bonus_items"] == 0
    # 没有可声称的条目 → 不产生 bonus 证据，也不该被算成「缺证据分项」
    assert not [item for item in body["evidence"] if item["dimension"] == "bonus"]
    assert "bonus" not in body["verification"]["dimensions_without_evidence"]
    assert body["verification"]["evidence_complete"] is True


def test_post_match_core_dimension_without_evidence_still_returns_422(
    client, session, monkeypatch
) -> None:
    """反向守住：核心分项（skills）拿不到证据时仍然 422，没有被 t13 一起放开。"""

    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    real_score_match = matching.score_match

    def strip_skills(*args, **kwargs):
        result = real_score_match(*args, **kwargs)
        result.evidence = [
            item for item in result.evidence if item["dimension"] != "skills"
        ]
        return result

    monkeypatch.setattr(matching, "score_match", strip_skills)

    response = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert response.status_code == 422, response.text

    error = response.json()["error"]
    assert error["code"] == "EVIDENCE_UNVERIFIED"
    assert error["details"][0]["dimension"] == "skills"
    assert error["details"][0]["quotes"] == []


# ---------------------------------------------------------------------------
# t14：GET /matches、POST /matches/{id}/rerun
# ---------------------------------------------------------------------------
def test_list_matches_returns_summary_shape(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)

    first = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    second = client.post(MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id})
    assert first.status_code == 201 and second.status_code == 201

    response = client.get(MATCH_URL)
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == MATCH_LIST_KEYS
    assert body["total"] == 2
    assert body["limit"] == 20
    for item in body["items"]:
        assert set(item) == MATCH_SUMMARY_KEYS
        # 摘要不带大字段（契约 §3.11）
        assert "evidence" not in item
        assert "gaps" not in item
        assert "verification" not in item

    newest = body["items"][0]  # created_at DESC
    assert newest["id"] == second.json()["id"]
    assert newest["rerun_of"] == first.json()["id"]
    assert newest["total_score"] == first.json()["total_score"]


def test_list_matches_filters_by_jd_id(client, session) -> None:
    jd_a = seed_jd(session)
    resume_a = seed_strong_resume(session)

    other_owner = str(uuid4())
    jd_b = seed_jd(session, owner_id=other_owner)
    resume_b = seed_strong_resume(session, owner_id=other_owner)

    client.post(MATCH_URL, json={"jd_id": jd_a.id, "resume_id": resume_a.id})
    seed_match(session, jd=jd_b, resume=resume_b, owner_id=other_owner)

    filtered = client.get(f"{MATCH_URL}?jd_id={jd_a.id}").json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["jd_id"] == jd_a.id

    # 别人的匹配看不到
    assert client.get(MATCH_URL).json()["total"] == 1

    # 非 UUID 的过滤参数 → 统一校验错误
    assert client.get(f"{MATCH_URL}?jd_id=not-a-uuid").status_code == 422


def test_rerun_match_returns_new_match_pointing_at_original(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    original = client.post(
        MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
    ).json()

    response = client.post(
        f"{MATCH_URL}/{original['id']}/rerun",
        json={"rubric_version": "rubric-v1.1.0", "prompt_version": "match-v1.0.0"},
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert set(body) == MATCH_KEYS
    assert body["id"] != original["id"]
    assert body["rerun_of"] == original["id"]
    assert body["rubric_version"] == "rubric-v1.1.0"
    assert body["prompt_version"] == "match-v1.0.0"
    assert body["input_hash"] == original["input_hash"]  # 同输入的稳定性对比前提
    assert body["total_score"] == original["total_score"]  # 规则引擎确定性
    assert body["evidence"] == original["evidence"]


def test_rerun_match_unknown_and_cross_user_return_404(client, session) -> None:
    unknown = client.post(f"{MATCH_URL}/{uuid4()}/rerun", json={})
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "NOT_FOUND"

    other_owner = str(uuid4())
    jd = seed_jd(session, owner_id=other_owner)
    resume = seed_strong_resume(session, owner_id=other_owner)
    foreign = seed_match(session, jd=jd, resume=resume, owner_id=other_owner)

    cross_user = client.post(f"{MATCH_URL}/{foreign.id}/rerun", json={})
    assert cross_user.status_code == 404
    assert cross_user.json()["error"]["code"] == "NOT_FOUND"


def test_rerun_match_unsupported_rubric_version_returns_422(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    original = client.post(
        MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
    ).json()

    response = client.post(
        f"{MATCH_URL}/{original['id']}/rerun",
        json={"rubric_version": "rubric-v9.9.9"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["allowed"] == ["rubric-v1.1.0"]
