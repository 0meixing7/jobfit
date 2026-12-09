"""路由表与全局错误信封的元信息测试（t15）。

作用：① 防止前端需要的端点被悄悄删掉/改名；② 未匹配路由的文案不能误导排查。
"""

from __future__ import annotations

API_PREFIX = "/api/v1"

# 前端 api.js 用到的全部路径（13 个操作落在 10 条路径上）
EXPECTED_PATHS = {
    f"{API_PREFIX}/jds",
    f"{API_PREFIX}/jds/{{jd_id}}",
    f"{API_PREFIX}/jds/{{jd_id}}/extract",
    f"{API_PREFIX}/matches",
    f"{API_PREFIX}/matches/{{match_id}}",
    f"{API_PREFIX}/matches/{{match_id}}/rerun",
    f"{API_PREFIX}/resumes",
    f"{API_PREFIX}/resumes/{{resume_id}}",
    f"{API_PREFIX}/applications",
    f"{API_PREFIX}/applications/{{application_id}}",
}


def test_openapi_lists_every_frontend_endpoint(client) -> None:
    schema = client.get(f"{API_PREFIX}/openapi.json")
    assert schema.status_code == 200

    paths = set(schema.json()["paths"])
    missing = EXPECTED_PATHS - paths
    assert not missing, f"OpenAPI 缺这些路径：{sorted(missing)}"


def test_unknown_route_returns_neutral_not_found(client) -> None:
    """路径拼错（如 /matches//rerun）不该被说成"post-MVP 端点未实现"。"""

    response = client.get(f"{API_PREFIX}/definitely-not-a-route")
    assert response.status_code == 404

    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert "post-MVP" not in error["message"]
    assert "不存在" in error["message"]
    assert error["request_id"]


def test_method_not_allowed_uses_error_envelope(client) -> None:
    response = client.delete(f"{API_PREFIX}/jds")
    assert response.status_code == 405

    error = response.json()["error"]
    assert set(error) == {"code", "message", "details", "request_id"}
    assert error["message"]
