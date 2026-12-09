"""GET /api/v1/applications 与 PATCH /api/v1/applications/{id} 的测试。

契约: docs/contracts.md §3.15 / §3.16 + §1.7 状态机
"""

from __future__ import annotations

from uuid import uuid4

from tests.contract_spec import (
    APPLICATION_CREATED_KEYS,
    APPLICATION_ITEM_KEYS,
    APPLICATION_JD_KEYS,
    APPLICATION_LIST_KEYS,
    APPLICATION_STATUS_KEYS,
    ERROR_KEYS,
)
from tests.data import (
    OTHER_JD_TEXT,
    seed_application,
    seed_jd,
    seed_match,
    seed_other_resume,
    seed_strong_resume,
    seed_weak_resume,
)

APPS_URL = "/api/v1/applications"


def _two_applications(session):
    jd_a = seed_jd(session)
    resume_a = seed_strong_resume(session)
    match_a = seed_match(session, jd=jd_a, resume=resume_a, total_score=85.1)
    app_a = seed_application(
        session, jd=jd_a, resume=resume_a, match=match_a, status="todo"
    )

    jd_b = seed_jd(
        session, raw_text=OTHER_JD_TEXT, extraction=None, extract_status="pending"
    )
    resume_b = seed_other_resume(session)
    app_b = seed_application(
        session, jd=jd_b, resume=resume_b, status="applied", channel="内推"
    )
    return app_a, app_b


def test_list_applications_returns_contract_shape(client, session) -> None:
    app_a, app_b = _two_applications(session)

    response = client.get(APPS_URL)
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == APPLICATION_LIST_KEYS
    assert body["total"] == 2
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert len(body["items"]) == 2

    # 列头计数（contract §3.15：前端不再二次聚合）
    assert set(body["counts_by_status"]) == APPLICATION_STATUS_KEYS
    assert body["counts_by_status"]["todo"] == 1
    assert body["counts_by_status"]["applied"] == 1
    assert body["counts_by_status"]["interview"] == 0
    assert body["counts_by_status"]["offer"] == 0
    assert body["counts_by_status"]["rejected"] == 0
    assert body["counts_by_status"]["ghosted"] == 0

    item = body["items"][0]
    assert set(item) == APPLICATION_ITEM_KEYS
    assert set(item["jd"]) == APPLICATION_JD_KEYS
    assert item["status"] in APPLICATION_STATUS_KEYS
    assert item["updated_at"].endswith("Z")

    scored = [row for row in body["items"] if row["id"] == app_a.id][0]
    assert scored["total_score"] == 85.1  # 取 match 的总分
    assert scored["jd"]["title"] == "AI Agent 研发工程师"
    assert scored["jd"]["company"] == "美团"

    unscored = [row for row in body["items"] if row["id"] == app_b.id][0]
    assert unscored["total_score"] is None


def test_list_applications_filters_by_status(client, session) -> None:
    _two_applications(session)

    body = client.get(f"{APPS_URL}?status=applied").json()
    assert body["total"] == 1
    assert [item["status"] for item in body["items"]] == ["applied"]
    # counts_by_status 是全量统计，不受 status 过滤影响
    assert body["counts_by_status"]["todo"] == 1


def test_list_applications_rejects_invalid_status(client) -> None:
    response = client.get(f"{APPS_URL}?status=done")
    assert response.status_code == 422

    error = response.json()["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "VALIDATION_ERROR"
    assert "ghosted" in error["details"][0]["allowed"]


def test_list_applications_rejects_invalid_order(client) -> None:
    response = client.get(f"{APPS_URL}?order=score.desc")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_list_applications_is_owner_scoped(client, session) -> None:
    other_owner = str(uuid4())
    jd = seed_jd(session, owner_id=other_owner)
    resume = seed_strong_resume(session, owner_id=other_owner)
    seed_application(session, jd=jd, resume=resume, owner_id=other_owner)

    body = client.get(APPS_URL).json()
    assert body["items"] == []
    assert body["total"] == 0

    # 用 X-Dev-User 切到该用户即可看到（AUTH_MODE=dev）
    other_body = client.get(APPS_URL, headers={"X-Dev-User": other_owner}).json()
    assert other_body["total"] == 1


def test_patch_application_applied_sets_applied_at(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)
    application = seed_application(session, jd=jd, resume=resume, status="todo")

    response = client.patch(
        f"{APPS_URL}/{application.id}",
        json={"status": "applied", "notes": "已投，等 HR"},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == APPLICATION_ITEM_KEYS
    assert body["status"] == "applied"
    assert body["applied_at"] is not None  # todo → applied 自动写入
    assert body["notes"] == "已投，等 HR"
    assert body["updated_at"].endswith("Z")


def test_patch_application_invalid_transition_returns_422(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)
    application = seed_application(session, jd=jd, resume=resume, status="offer")

    response = client.patch(
        f"{APPS_URL}/{application.id}", json={"status": "interview"}
    )
    assert response.status_code == 422

    error = response.json()["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "INVALID_TRANSITION"
    assert error["details"][0] == {"from": "offer", "to": "interview", "allowed": []}


def test_patch_application_stale_expected_updated_at_returns_409(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)
    application = seed_application(session, jd=jd, resume=resume, status="todo")

    response = client.patch(
        f"{APPS_URL}/{application.id}",
        json={
            "status": "applied",
            "expected_updated_at": "2020-01-01T00:00:00Z",
        },
    )
    assert response.status_code == 409

    error = response.json()["error"]
    assert error["code"] == "CONFLICT"
    assert error["details"][0]["expected_updated_at"] == "2020-01-01T00:00:00Z"


def test_patch_application_unknown_id_returns_404(client) -> None:
    response = client.patch(f"{APPS_URL}/{uuid4()}", json={"notes": "x"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_patch_application_requires_at_least_one_field(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)
    application = seed_application(session, jd=jd, resume=resume)

    response = client.patch(f"{APPS_URL}/{application.id}", json={})
    assert response.status_code == 422

    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["field"] == "body"


def test_patch_application_notes_only_keeps_status(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)
    application = seed_application(session, jd=jd, resume=resume, status="interview")

    response = client.patch(
        f"{APPS_URL}/{application.id}", json={"notes": "一面 12/16 14:00"}
    )
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "interview"
    assert body["notes"] == "一面 12/16 14:00"


# ---------------------------------------------------------------------------
# POST /applications（contract §3.14，前端「加入看板」按钮）
# ---------------------------------------------------------------------------
def test_post_application_creates_card_with_contract_fields(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    match = seed_match(session, jd=jd, resume=resume, total_score=85.1)

    response = client.post(
        APPS_URL,
        json={
            "match_id": match.id,
            "jd_id": jd.id,
            "resume_id": resume.id,
            "status": "todo",
            "channel": "官网",
            "notes": "简历已按 JD 调整",
        },
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert set(body) == APPLICATION_CREATED_KEYS
    assert set(body["jd"]) == APPLICATION_JD_KEYS
    assert body["jd"]["company"] == "美团"
    assert body["jd"]["title"] == "AI Agent 研发工程师"
    assert body["match_id"] == match.id
    assert body["jd_id"] == jd.id
    assert body["resume_id"] == resume.id
    assert body["status"] == "todo"
    assert body["channel"] == "官网"
    assert body["notes"] == "简历已按 JD 调整"
    assert body["applied_at"] is None
    assert body["total_score"] == 85.1
    assert body["created_at"].endswith("Z")
    assert body["updated_at"].endswith("Z")

    # 建完立刻能在看板列表里看到（前端加卡后直接刷新看板）
    listed = client.get(APPS_URL).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == body["id"]
    assert listed["counts_by_status"]["todo"] == 1


def test_post_application_duplicate_returns_409(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_strong_resume(session)
    payload = {"jd_id": jd.id, "resume_id": resume.id}

    first = client.post(APPS_URL, json=payload)
    assert first.status_code == 201, first.text

    second = client.post(APPS_URL, json=payload)
    assert second.status_code == 409, second.text

    error = second.json()["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "CONFLICT"
    assert error["details"][0]["application_id"] == first.json()["id"]


def test_post_application_unknown_jd_returns_404(client, session) -> None:
    resume = seed_strong_resume(session)

    response = client.post(
        APPS_URL, json={"jd_id": str(uuid4()), "resume_id": resume.id}
    )
    assert response.status_code == 404

    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"


def test_post_application_cross_user_resume_returns_404(client, session) -> None:
    jd = seed_jd(session)
    other_resume = seed_strong_resume(session, owner_id=str(uuid4()))

    response = client.post(
        APPS_URL, json={"jd_id": jd.id, "resume_id": other_resume.id}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_post_application_applied_status_sets_applied_at(client, session) -> None:
    jd = seed_jd(session)
    resume = seed_weak_resume(session)

    response = client.post(
        APPS_URL,
        json={"jd_id": jd.id, "resume_id": resume.id, "status": "applied"},
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["status"] == "applied"
    assert body["applied_at"] is not None
