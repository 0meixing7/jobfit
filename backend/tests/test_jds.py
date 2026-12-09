"""POST /api/v1/jds 的契约与失败路径测试（contract §3.3 / §4.2）。"""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select

from jobfit_api.llm.base import LLMError
from jobfit_api.models import JDRow, RunRow
from tests.contract_spec import (
    ERROR_KEYS,
    JD_DETAIL_KEYS,
    JD_KEYS,
    JD_LIST_KEYS,
    JD_SUMMARY_KEYS,
)
from tests.data import (
    JD_EXTRACTION,
    JD_TEXT,
    OTHER_JD_TEXT,
    REAL_JD_PAYLOAD_TEXT,
    REAL_MODEL_JD_EXTRACTION,
    seed_jd,
)
from tests.fakes import FakeLLM

JD_URL = "/api/v1/jds"


def _bad_extraction() -> dict:
    """把 quote 改成 JD 原文里不存在的句子 → 语义校验必失败。"""

    bad = deepcopy(JD_EXTRACTION)
    bad["must_skills"][0]["quote"] = "简历里根本没有这句话"
    return bad


def test_post_jds_success_matches_contract(client) -> None:
    response = client.post(
        JD_URL,
        json={
            "raw_text": JD_TEXT,
            "source_url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=1",
            "source_platform": "meituan",
        },
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert set(body) == JD_KEYS  # 逐字一致：不多字段、不少字段
    assert body["deduped"] is False
    assert body["extract_status"] == "succeeded"
    assert body["extract_error"] is None
    assert body["company"] == "美团"
    assert body["title"] == "AI Agent 研发工程师"
    assert body["location"] == "北京"
    assert body["seniority"] == "senior"
    assert body["employment_type"] == "full_time"
    assert body["years_min"] == 3.0
    assert body["years_max"] is None
    assert body["education_min"] == "bachelor"
    assert body["content_hash"].startswith("sha256:")
    assert body["extract_model"] == "fake-deepseek-chat"
    assert body["prompt_version"] == "jd-extract-v1.0.0"
    assert body["extracted"]["must_skills"][0] == {
        "name": "Python",
        "quote": "熟练掌握 Python",
    }
    assert body["created_at"].endswith("Z")
    # 响应头（contract §0）
    assert response.headers["X-Contract-Version"] == "1.0.0"
    assert response.headers["X-Request-Id"]


def test_post_jds_same_content_is_deduped(client) -> None:
    first = client.post(JD_URL, json={"raw_text": JD_TEXT})
    assert first.status_code == 201

    # 行尾空白会被规范化掉 → 内容相同 → 幂等返回既有行
    second = client.post(JD_URL, json={"raw_text": JD_TEXT + "\n   "})
    assert second.status_code == 201

    first_body, second_body = first.json(), second.json()
    assert second_body["deduped"] is True
    assert second_body["id"] == first_body["id"]


def test_post_jds_extract_false_only_stores_raw_text(client) -> None:
    body = client.post(JD_URL, json={"raw_text": JD_TEXT, "extract": False}).json()

    assert body["extract_status"] == "pending"
    assert body["extracted"] is None
    assert body["extract_error"] is None
    assert body["title"]  # 未抽取时用首行做兜底标题
    assert body["raw_text"].startswith("AI Agent 研发工程师")


def test_post_jds_retries_once_then_succeeds(app, client) -> None:
    app.state.llm = FakeLLM(script=[_bad_extraction(), deepcopy(JD_EXTRACTION)])

    response = client.post(JD_URL, json={"raw_text": JD_TEXT})
    assert response.status_code == 201, response.text
    assert response.json()["extract_status"] == "succeeded"

    calls = app.state.llm.calls
    assert len(calls) == 2
    assert "validation_errors" in calls[1]["payload"]  # 校验错误被回灌


def test_post_jds_invalid_extraction_returns_422_and_keeps_raw_text(
    app, client, session
) -> None:
    app.state.llm = FakeLLM(script=[_bad_extraction(), _bad_extraction()])

    response = client.post(JD_URL, json={"raw_text": JD_TEXT})
    assert response.status_code == 422, response.text

    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "EXTRACTION_INVALID_JSON"
    assert "已重试 1 次" in error["message"]
    assert error["details"][0]["jd_id"]
    assert error["details"][0]["field"] == "extracted.must_skills[0].quote"
    assert error["details"][0]["issue"] == "quote_not_substring"
    assert error["request_id"]

    assert len(app.state.llm.calls) == 2  # 只重试 1 次

    session.rollback()
    jd_row = session.execute(select(JDRow)).scalars().one()
    assert jd_row.extract_status == "failed"
    assert "不满足 schema" in (jd_row.extract_error or "")
    assert jd_row.raw_text.startswith("AI Agent 研发工程师")

    run_row = session.execute(select(RunRow)).scalars().one()
    assert run_row.purpose == "extract_jd"
    assert run_row.status == "failed"
    assert run_row.error_code == "EXTRACTION_INVALID_JSON"
    assert run_row.id == error["request_id"]  # run.id == X-Request-Id


def test_post_jds_llm_failure_returns_502_not_500(app, client, session) -> None:
    app.state.llm = FakeLLM(script=[LLMError("upstream timeout (12s)")])

    response = client.post(JD_URL, json={"raw_text": JD_TEXT})
    assert response.status_code == 502, response.text

    error = response.json()["error"]
    assert error["code"] == "EXTRACTION_FAILED"
    assert "upstream timeout" in error["message"]
    assert error["details"][0]["model"] == "fake-deepseek-chat"

    session.rollback()
    jd_row = session.execute(select(JDRow)).scalars().one()
    assert jd_row.extract_status == "failed"
    assert jd_row.extracted is None


def test_post_jds_raw_text_too_short_returns_422(client) -> None:
    response = client.post(JD_URL, json={"raw_text": "太短的 JD"})
    assert response.status_code == 422

    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["field"] == "raw_text"
    assert "at least 40 characters" in error["details"][0]["issue"]


def test_post_jds_raw_text_too_large_returns_413(client) -> None:
    response = client.post(JD_URL, json={"raw_text": "x" * 20001})
    assert response.status_code == 413

    error = response.json()["error"]
    assert error["code"] == "PAYLOAD_TOO_LARGE"
    assert error["details"][0]["field"] == "raw_text"


def test_post_jds_unknown_field_returns_422(client) -> None:
    response = client.post(
        JD_URL, json={"raw_text": JD_TEXT, "not_in_contract": True}
    )
    assert response.status_code == 422

    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"][0]["field"] == "not_in_contract"


# ---------------------------------------------------------------------------
# t10 P0：真实 deepseek-chat 输出的中文枚举值（captain 实测 502 的那条 payload）
# ---------------------------------------------------------------------------
def test_post_jds_with_real_model_chinese_enums_returns_201(app, client) -> None:
    """模型给 "本科"/"全职"/"年限"/"中文" 时必须归一化后 201，而不是 502。"""

    app.state.llm = FakeLLM(script=[deepcopy(REAL_MODEL_JD_EXTRACTION)])

    response = client.post(
        JD_URL,
        json={
            "raw_text": REAL_JD_PAYLOAD_TEXT,
            "company": "测试公司",
            "title": "AI Agent 开发工程师",
        },
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert set(body) == JD_KEYS
    assert body["extract_status"] == "succeeded"
    assert body["extract_error"] is None

    # 中文枚举被映射回契约值，字段一个没丢
    assert body["education_min"] == "bachelor"
    assert body["employment_type"] == "full_time"
    assert body["seniority"] == "unknown"
    assert body["extracted"]["language"] == "zh"
    assert body["extracted"]["hard_requirements"][0]["kind"] == "years"

    # 枚举取值必须落在契约集合内（枚举本身没有被扩）
    assert body["education_min"] in {
        "none",
        "associate",
        "bachelor",
        "master",
        "phd",
        "unknown",
    }
    assert body["seniority"] in {
        "intern",
        "junior",
        "mid",
        "senior",
        "staff",
        "unknown",
    }
    assert body["employment_type"] in {
        "full_time",
        "part_time",
        "intern",
        "contract",
        "unknown",
    }


def test_post_jds_unrecognized_enum_falls_back_to_unknown(app, client) -> None:
    """认不出的枚举值 → unknown / other，仍然 201（不 500、不 502、不丢字段）。"""

    recorded = deepcopy(REAL_MODEL_JD_EXTRACTION)
    recorded["education_min"] = "看情况"
    recorded["seniority"] = None
    recorded["hard_requirements"][0]["kind"] = "门槛?"
    app.state.llm = FakeLLM(script=[recorded])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["education_min"] == "unknown"
    assert body["seniority"] == "unknown"
    assert body["extracted"]["hard_requirements"][0]["kind"] == "other"


# ---------------------------------------------------------------------------
# t11：模型返回契约外的键（真实 deepseek 会返回 `missing`）——必须忽略 + 记录，不能 422
# ---------------------------------------------------------------------------
def test_post_jds_ignores_extra_model_fields(app, client, session) -> None:
    recorded = deepcopy(REAL_MODEL_JD_EXTRACTION)
    recorded["missing"] = ["education_min"]
    recorded["reasoning"] = "模型的自言自语"
    recorded["must_skills"][0]["confidence"] = 0.9
    app.state.llm = FakeLLM(script=[recorded])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["extract_status"] == "succeeded"
    # 多余字段不进 extracted（也不报错）
    assert "missing" not in body["extracted"]
    assert "reasoning" not in body["extracted"]
    assert "confidence" not in body["extracted"]["must_skills"][0]

    # 但也不是静默丢弃：记录在 run.payload 里可审计
    session.rollback()
    run = (
        session.execute(select(RunRow).where(RunRow.purpose == "extract_jd"))
        .scalars()
        .one()
    )
    assert run.status == "succeeded"
    warnings = run.payload["warnings"]
    assert any("契约之外的字段" in warning for warning in warnings)
    assert any("missing" in warning for warning in warnings)
    assert run.payload["dropped_fields"]


def test_post_jds_extra_field_with_chinese_enums_still_returns_201(app, client) -> None:
    recorded = deepcopy(REAL_MODEL_JD_EXTRACTION)  # 本身就带中文枚举
    recorded["missing"] = ["education"]
    recorded["confidence"] = 0.42
    app.state.llm = FakeLLM(script=[recorded])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["education_min"] == "bachelor"
    assert body["employment_type"] == "full_time"
    assert "missing" not in body["extracted"]


# ---------------------------------------------------------------------------
# t12：逐条容错（别名归一 + 单条失败只丢该条 + 整单不可用才失败）
# ---------------------------------------------------------------------------
def test_post_jds_aliases_skill_key_to_name(app, client, session) -> None:
    """模型用 skill/text 代替 name 时，归一成 name 而不是整单失败。"""

    recorded = deepcopy(REAL_MODEL_JD_EXTRACTION)
    recorded["must_skills"] = [
        {"skill": "Python", "quote": "熟练掌握 Python"},
        {"text": "LangGraph", "quote": "熟悉 LangChain / LangGraph 等 Agent 框架"},
        {"name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验"},
    ]
    app.state.llm = FakeLLM(script=[recorded])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 201, response.text

    body = response.json()
    assert [item["name"] for item in body["extracted"]["must_skills"]] == [
        "Python",
        "LangGraph",
        "RAG",
    ]

    session.rollback()
    run = (
        session.execute(select(RunRow).where(RunRow.purpose == "extract_jd"))
        .scalars()
        .one()
    )
    assert "must_skills[0].skill → must_skills[0].name" in run.payload["aliased_items"]
    # 非契约键被剔除这件事也有记录
    assert "must_skills[0].skill" in run.payload["dropped_fields"]


def test_post_jds_drops_only_the_invalid_item(app, client, session) -> None:
    """一条完全没用的 item 只丢它自己，其余保留，仍然 201。"""

    recorded = deepcopy(REAL_MODEL_JD_EXTRACTION)
    recorded["must_skills"] = [
        {"name": "Python", "quote": "熟练掌握 Python"},
        {"foo": "bar"},  # 既没 name 也没 quote → 丢弃
        {"name": "RAG", "quote": "有 RAG 检索增强与向量数据库实战经验"},
    ]
    app.state.llm = FakeLLM(script=[recorded])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 201, response.text

    body = response.json()
    assert [item["name"] for item in body["extracted"]["must_skills"]] == [
        "Python",
        "RAG",
    ]

    session.rollback()
    run = (
        session.execute(select(RunRow).where(RunRow.purpose == "extract_jd"))
        .scalars()
        .one()
    )
    assert run.payload["dropped_items"]
    assert run.payload["dropped_items"][0]["field"] == "must_skills[1]"


def test_post_jds_all_items_invalid_returns_422(app, client) -> None:
    """三类要求全部抽不出来（每条都无效）→ 这才是整单不可用，必须失败。

    契约 §2：schema/结果不可用是 422 EXTRACTION_INVALID_JSON；502 留给模型/网络故障。
    """

    broken = deepcopy(REAL_MODEL_JD_EXTRACTION)
    broken["must_skills"] = [{"foo": "bar"}]
    broken["nice_skills"] = []
    broken["hard_requirements"] = [{}]
    app.state.llm = FakeLLM(script=[deepcopy(broken), deepcopy(broken)])

    response = client.post(JD_URL, json={"raw_text": REAL_JD_PAYLOAD_TEXT})
    assert response.status_code == 422, response.text

    error = response.json()["error"]
    assert error["code"] == "EXTRACTION_INVALID_JSON"
    assert "整单不可用" in error["message"]


# ---------------------------------------------------------------------------
# t14：GET /jds、GET /jds/{id}、POST /jds/{id}/extract
# ---------------------------------------------------------------------------
def test_list_jds_returns_contract_shape(client, session) -> None:
    seed_jd(session)
    seed_jd(session, raw_text=OTHER_JD_TEXT, extraction=None, extract_status="pending")
    seed_jd(session, owner_id=str(uuid4()))  # 别人的 JD 不该出现

    response = client.get(JD_URL)
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == JD_LIST_KEYS
    assert body["total"] == 2
    assert body["limit"] == 20
    assert body["offset"] == 0
    for item in body["items"]:
        assert set(item) == JD_SUMMARY_KEYS
        assert item["created_at"].endswith("Z")
    assert "AI Agent 研发工程师" in {item["title"] for item in body["items"]}


def test_list_jds_filters_by_company_and_keyword(client, session) -> None:
    seed_jd(session)
    seed_jd(session, raw_text=OTHER_JD_TEXT, extraction=None, extract_status="pending")

    by_company = client.get(f"{JD_URL}?company=美团").json()
    assert by_company["total"] == 1
    assert by_company["items"][0]["company"] == "美团"

    by_keyword = client.get(f"{JD_URL}?q=数据分析").json()
    assert by_keyword["total"] == 1
    assert "raw_text" not in by_keyword["items"][0]  # 摘要不带大字段

    assert client.get(f"{JD_URL}?limit=0").status_code == 422


def test_get_jd_detail_returns_contract_shape(client, session) -> None:
    row = seed_jd(session)

    response = client.get(f"{JD_URL}/{row.id}")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == JD_DETAIL_KEYS  # §3.5：§3.3 去掉 deduped
    assert "deduped" not in body
    assert body["id"] == row.id
    assert body["title"] == "AI Agent 研发工程师"
    assert body["raw_text"].startswith("AI Agent 研发工程师")
    assert body["extracted"]["must_skills"][0]["name"] == "Python"


def test_get_jd_unknown_and_cross_user_return_404(client, session) -> None:
    other = seed_jd(session, owner_id=str(uuid4()))

    unknown = client.get(f"{JD_URL}/{uuid4()}")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "NOT_FOUND"

    cross_user = client.get(f"{JD_URL}/{other.id}")
    assert cross_user.status_code == 404
    assert cross_user.json()["error"]["code"] == "NOT_FOUND"


def test_reextract_jd_recovers_from_failed_state(app, client, session) -> None:
    row = seed_jd(session, extract_status="failed", extraction=None)
    assert row.extracted is None

    response = client.post(f"{JD_URL}/{row.id}/extract", json={"force": True})
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == JD_DETAIL_KEYS
    assert body["extract_status"] == "succeeded"
    assert body["extract_error"] is None
    assert body["title"] == "AI Agent 研发工程师"
    assert body["extracted"]["must_skills"]
    assert len(app.state.llm.calls) == 1


def test_reextract_jd_is_idempotent_without_force(app, client, session) -> None:
    row = seed_jd(session, extract_status="failed", extraction=None)

    first = client.post(f"{JD_URL}/{row.id}/extract", json={"force": True})
    assert first.status_code == 200
    calls_after_first = len(app.state.llm.calls)

    second = client.post(f"{JD_URL}/{row.id}/extract", json={"force": False})
    assert second.status_code == 200, second.text
    assert second.json()["id"] == row.id
    # 已经成功过 → 幂等返回，不再调用模型（FakeLLM 脚本已空，再调会直接炸）
    assert len(app.state.llm.calls) == calls_after_first


def test_reextract_jd_llm_failure_returns_502(app, client, session) -> None:
    row = seed_jd(session, extract_status="pending", extraction=None)
    app.state.llm = FakeLLM(script=[LLMError("upstream timeout (12s)")])

    response = client.post(f"{JD_URL}/{row.id}/extract", json={})
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "EXTRACTION_FAILED"

    session.rollback()
    refreshed = (
        session.execute(select(JDRow).where(JDRow.id == row.id)).scalars().one()
    )
    assert refreshed.extract_status == "failed"
    assert refreshed.extract_error


def test_reextract_jd_cross_user_and_bad_prompt_version(client, session) -> None:
    other = seed_jd(session, owner_id=str(uuid4()))
    assert client.post(f"{JD_URL}/{other.id}/extract", json={}).status_code == 404

    mine = seed_jd(session, extract_status="failed", extraction=None)
    response = client.post(
        f"{JD_URL}/{mine.id}/extract", json={"prompt_version": "jd-extract-v9.9.9"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["allowed"] == [
        "jd-extract-v1.0.0"
    ]


def test_reextract_jd_without_body_returns_200(app, client, session) -> None:
    """t15 P0：前端 reExtractJd 不带 body → 必须 200（缺省等价 {"force": false}）。"""

    row = seed_jd(session, extract_status="failed", extraction=None)

    response = client.post(f"{JD_URL}/{row.id}/extract")  # 注意：没有 json=
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["extract_status"] == "succeeded"
    assert body["extracted"]["must_skills"]

    # 再点一次（仍不带 body）→ 已成功 → 幂等返回，不再消耗模型调用
    calls_after_first = len(app.state.llm.calls)
    again = client.post(f"{JD_URL}/{row.id}/extract")
    assert again.status_code == 200, again.text
    assert again.json()["id"] == row.id
    assert len(app.state.llm.calls) == calls_after_first
