"""GET /resumes、GET /resumes/{id} 的契约与失败路径（contract §3.9）。"""

from __future__ import annotations

from uuid import uuid4

from tests.contract_spec import (
    ERROR_KEYS,
    RESUME_DETAIL_KEYS,
    RESUME_LIST_ITEM_KEYS,
    RESUME_LIST_KEYS,
)
from tests.data import seed_strong_resume, seed_weak_resume

RESUMES_URL = "/api/v1/resumes"


def test_list_resumes_returns_contract_shape(client, session) -> None:
    strong = seed_strong_resume(session)
    weak = seed_weak_resume(session)

    response = client.get(RESUMES_URL)
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == RESUME_LIST_KEYS
    assert set(body["items"][0]) == RESUME_LIST_ITEM_KEYS
    assert body["total"] == 2
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert len(body["items"]) == 2

    by_id = {item["id"]: item for item in body["items"]}
    assert by_id[strong.id]["skill_count"] == len(strong.skills or [])
    assert by_id[strong.id]["is_default"] is False
    assert by_id[weak.id]["is_default"] is True
    assert by_id[weak.id]["extract_status"] == "succeeded"
    assert by_id[weak.id]["created_at"].endswith("Z")


def test_list_resumes_filters_is_default_and_is_owner_scoped(client, session) -> None:
    seed_weak_resume(session)  # 当前用户，is_default=True
    seed_strong_resume(session)  # 当前用户，is_default=False
    seed_strong_resume(  # 别人的简历，不允许出现在列表里
        session, owner_id=str(uuid4()), is_default=True
    )

    body = client.get(RESUMES_URL).json()
    assert body["total"] == 2

    default_only = client.get(f"{RESUMES_URL}?is_default=true").json()
    assert default_only["total"] == 1
    assert default_only["items"][0]["is_default"] is True


def test_get_resume_detail_returns_contract_shape(client, session) -> None:
    resume = seed_strong_resume(session)

    response = client.get(f"{RESUMES_URL}/{resume.id}")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == RESUME_DETAIL_KEYS
    assert body["id"] == resume.id
    assert body["name"] == resume.name
    assert body["owner_id"] == resume.owner_id
    assert len(body["skills"]) == len(resume.skills or [])
    # 证据引文必须是简历原文的逐字子串（匹配页右侧栏直接展示）
    assert body["skills"][0]["evidence_quote"] in resume.raw_text
    assert body["is_default"] is False
    assert body["updated_at"].endswith("Z")


def test_get_resume_unknown_returns_404(client) -> None:
    response = client.get(f"{RESUMES_URL}/{uuid4()}")
    assert response.status_code == 404

    error = response.json()["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "NOT_FOUND"


def test_get_resume_cross_user_returns_404(client, session) -> None:
    other = seed_strong_resume(session, owner_id=str(uuid4()))

    response = client.get(f"{RESUMES_URL}/{other.id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
