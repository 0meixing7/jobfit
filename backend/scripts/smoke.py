"""不依赖 pytest 的自检脚本（本机没装 pytest 时用它验收）。

用法::

    cd jobfit/backend
    python scripts/smoke.py

覆盖：4 个 MVP 端点的正常路径 + 契约要求的失败路径（抽取失败重试、502、404、
非法状态流转、并发冲突、owner 隔离、响应头）。全部通过时退出码为 0。

注意：这是**开发期自检**，不是 pytest 的替代品；pytest 用例见 tests/。
"""

from __future__ import annotations

import sys
import traceback
from copy import deepcopy
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from jobfit_api.config import DEV_USER_ID, Settings  # noqa: E402
from jobfit_api.llm.base import LLMError, LLMResponse  # noqa: E402
from jobfit_api.main import create_app  # noqa: E402
from tests.contract_spec import JD_KEYS  # noqa: E402
from tests.data import (  # noqa: E402
    JD_EXTRACTION,
    JD_TEXT,
    OTHER_JD_TEXT,
    seed_application,
    seed_jd,
    seed_match,
    seed_other_resume,
    seed_strong_resume,
    seed_weak_resume,
)

JD_URL = "/api/v1/jds"
MATCH_URL = "/api/v1/matches"
APPS_URL = "/api/v1/applications"

RESULTS: list[tuple[str, bool, str]] = []


class FakeLLM:
    model_name = "fake-deepseek-chat"

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def complete_json(self, *, task, payload, attempt=1):
        self.calls.append({"task": task, "attempt": attempt, "payload": payload})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(data=item, model=self.model_name, latency_ms=3)


def check(name: str):
    def decorator(func):
        def wrapper() -> None:
            try:
                func()
            except Exception as exc:  # noqa: BLE001
                RESULTS.append((name, False, f"{exc.__class__.__name__}: {exc}"))
                traceback.print_exc()
            else:
                RESULTS.append((name, True, ""))

        wrapper.__name__ = func.__name__
        return wrapper

    return decorator


def make_client(llm) -> tuple[TestClient, dict]:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        auth_mode="dev",
        dev_user_id=DEV_USER_ID,
        llm_api_key=None,
    )
    app = create_app(settings=settings, llm=llm)
    return TestClient(app), {"app": app, "session_factory": app.state.sessionmaker}


def bad_extraction() -> dict:
    bad = deepcopy(JD_EXTRACTION)
    bad["must_skills"][0]["quote"] = "这句话在 JD 原文里不存在"
    return bad


@check("POST /jds 正常路径（201 + 契约字段 + 响应头）")
def smoke_jds_success() -> None:
    client, _ctx = make_client(FakeLLM([deepcopy(JD_EXTRACTION)]))
    with client:
        response = client.post(JD_URL, json={"raw_text": JD_TEXT})
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["extract_status"] == "succeeded"
        assert body["title"] == "AI Agent 研发工程师"
        assert body["deduped"] is False
        assert set(body) == JD_KEYS
        assert response.headers["X-Contract-Version"] == "1.0.0"
        assert response.headers["X-Request-Id"]


@check("POST /jds 抽取失败：重试 1 次 → 422，且原文已落库")
def smoke_jds_invalid_extraction() -> None:
    llm = FakeLLM([bad_extraction(), bad_extraction()])
    client, ctx = make_client(llm)
    with client:
        response = client.post(JD_URL, json={"raw_text": JD_TEXT})
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "EXTRACTION_INVALID_JSON"
        assert len(llm.calls) == 2
        assert "validation_errors" in llm.calls[1]["payload"]

        session = ctx["session_factory"]()
        try:
            from sqlalchemy import select

            from jobfit_api.models import JDRow

            row = session.execute(select(JDRow)).scalars().one()
            assert row.extract_status == "failed"
            assert row.raw_text.startswith("AI Agent 研发工程师")
        finally:
            session.close()


@check("POST /jds 模型失败 → 502（不是 500）")
def smoke_jds_llm_failure() -> None:
    client, _ctx = make_client(FakeLLM([LLMError("upstream timeout (12s)")]))
    with client:
        response = client.post(JD_URL, json={"raw_text": JD_TEXT})
        assert response.status_code == 502, response.text
        assert response.json()["error"]["code"] == "EXTRACTION_FAILED"


@check("POST /matches 正常路径（5 分项 + 证据逐字可校验）")
def smoke_matches_success() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        jd = seed_jd(session)
        resume = seed_strong_resume(session)
        with client:
            response = client.post(
                MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
            )
            assert response.status_code == 201, response.text
            body = response.json()
            assert set(body["subscores"]) == {
                "skills",
                "experience",
                "keywords",
                "hard_requirements",
                "bonus",
            }
            assert body["verdict"] == "match"
            assert body["run_id"] == response.headers["X-Request-Id"]
            for item in body["evidence"]:
                assert item["verified"] is True
                assert item["jd_quote"] in jd.raw_text
                assert item["resume_quote"] in resume.raw_text
            assert body["verification"]["evidence_complete"] is True
    finally:
        session.close()


@check("POST /matches 硬性要求 fail → 总分封顶 55 且 verdict != match")
def smoke_matches_cap() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        jd = seed_jd(session)
        resume = seed_weak_resume(session)
        with client:
            response = client.post(
                MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
            )
            assert response.status_code == 201, response.text
            body = response.json()
            assert body["total_score"] <= 55.0, body["total_score"]
            assert body["verdict"] != "match"
            assert body["gaps"][0]["severity"] == "blocker"
    finally:
        session.close()


@check("POST /matches 未知 JD → 404 NOT_FOUND")
def smoke_matches_not_found() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        resume = seed_strong_resume(session)
        with client:
            response = client.post(
                MATCH_URL,
                json={
                    "jd_id": "00000000-0000-4000-8000-000000000000",
                    "resume_id": resume.id,
                },
            )
            assert response.status_code == 404, response.text
            assert response.json()["error"]["code"] == "NOT_FOUND"
    finally:
        session.close()


@check("GET /applications 列表 + counts_by_status + owner 隔离")
def smoke_applications_list() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        jd = seed_jd(session)
        resume = seed_strong_resume(session)
        match = seed_match(session, jd=jd, resume=resume, total_score=85.1)
        seed_application(session, jd=jd, resume=resume, match=match, status="todo")

        jd_b = seed_jd(
            session, raw_text=OTHER_JD_TEXT, extraction=None, extract_status="pending"
        )
        resume_b = seed_other_resume(session)
        seed_application(session, jd=jd_b, resume=resume_b, status="applied")

        with client:
            body = client.get(APPS_URL).json()
            assert body["total"] == 2
            assert body["counts_by_status"]["todo"] == 1
            assert body["counts_by_status"]["applied"] == 1
            assert set(body["counts_by_status"]) == {
                "todo",
                "applied",
                "interview",
                "offer",
                "rejected",
                "ghosted",
            }
            assert len(body["items"]) == 2
    finally:
        session.close()


@check("PATCH /applications/{id} 状态流转 + 非法流转 422 + 并发冲突 409")
def smoke_applications_patch() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        jd = seed_jd(session)
        resume = seed_weak_resume(session)
        application = seed_application(session, jd=jd, resume=resume, status="todo")

        with client:
            ok = client.patch(
                f"{APPS_URL}/{application.id}", json={"status": "applied"}
            )
            assert ok.status_code == 200, ok.text
            assert ok.json()["applied_at"] is not None

            illegal = client.patch(
                f"{APPS_URL}/{application.id}", json={"status": "interview"}
            )
            assert illegal.status_code == 200, illegal.text  # applied → interview 合法

            terminal = client.patch(
                f"{APPS_URL}/{application.id}", json={"status": "interview"}
            )
            assert terminal.status_code == 200

            stale = client.patch(
                f"{APPS_URL}/{application.id}",
                json={
                    "notes": "x",
                    "expected_updated_at": "2020-01-01T00:00:00Z",
                },
            )
            assert stale.status_code == 409, stale.text
            assert stale.json()["error"]["code"] == "CONFLICT"

            bad_transition = client.patch(
                f"{APPS_URL}/{application.id}", json={"status": "todo"}
            )
            assert bad_transition.status_code == 422, bad_transition.text
            assert bad_transition.json()["error"]["code"] == "INVALID_TRANSITION"
    finally:
        session.close()


@check("t8 新增 4 端点：GET /resumes、GET /resumes/{id}、GET /matches/{id}、POST /applications(+409)")
def smoke_p0_endpoints() -> None:
    client, ctx = make_client(FakeLLM([]))
    session = ctx["session_factory"]()
    try:
        jd = seed_jd(session)
        resume = seed_strong_resume(session)
        with client:
            resumes = client.get("/api/v1/resumes")
            assert resumes.status_code == 200, resumes.text
            body = resumes.json()
            assert body["total"] == 1
            assert body["items"][0]["id"] == resume.id

            detail = client.get(f"/api/v1/resumes/{resume.id}")
            assert detail.status_code == 200, detail.text
            assert detail.json()["id"] == resume.id
            assert detail.json()["skills"]

            missing = client.get("/api/v1/resumes/00000000-0000-4000-8000-000000000000")
            assert missing.status_code == 404, missing.text

            created = client.post(
                MATCH_URL, json={"jd_id": jd.id, "resume_id": resume.id}
            )
            assert created.status_code == 201, created.text
            match_id = created.json()["id"]

            match_detail = client.get(f"{MATCH_URL}/{match_id}")
            assert match_detail.status_code == 200, match_detail.text
            assert match_detail.json()["subscores"] == created.json()["subscores"]
            assert match_detail.json()["id"] == match_id

            application = client.post(
                APPS_URL,
                json={"match_id": match_id, "jd_id": jd.id, "resume_id": resume.id},
            )
            assert application.status_code == 201, application.text
            assert application.json()["total_score"] == created.json()["total_score"]

            duplicate = client.post(
                APPS_URL, json={"jd_id": jd.id, "resume_id": resume.id}
            )
            assert duplicate.status_code == 409, duplicate.text
            assert duplicate.json()["error"]["code"] == "CONFLICT"
    finally:
        session.close()


CHECKS = [
    smoke_jds_success,
    smoke_jds_invalid_extraction,
    smoke_jds_llm_failure,
    smoke_matches_success,
    smoke_matches_cap,
    smoke_matches_not_found,
    smoke_applications_list,
    smoke_applications_patch,
    smoke_p0_endpoints,
]


def main() -> int:
    for check_fn in CHECKS:
        check_fn()

    failed = [item for item in RESULTS if not item[1]]
    print()
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  <- {detail}" if detail else ""))
    print()
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
