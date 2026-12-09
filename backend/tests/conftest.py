"""pytest fixtures：内存 SQLite + FakeLLM，不依赖任何真实 API key。"""

from __future__ import annotations

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from jobfit_api.config import DEV_USER_ID, Settings
from jobfit_api.main import create_app
from tests.data import JD_EXTRACTION
from tests.fakes import FakeLLM


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///:memory:",
        auth_mode="dev",
        dev_user_id=DEV_USER_ID,
        llm_api_key=None,
    )


@pytest.fixture()
def fake_llm() -> FakeLLM:
    """默认脚本：一次就返回合法 JD 抽取结果（deepcopy 防止用例互相污染）。"""

    return FakeLLM(script=[deepcopy(JD_EXTRACTION)])


@pytest.fixture()
def app(settings: Settings, fake_llm: FakeLLM):
    return create_app(settings=settings, llm=fake_llm)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def session(app):
    """与 HTTP 端点共用同一个内存库（StaticPool），用于造数据与断言落库。"""

    session_factory = app.state.sessionmaker
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def owner_id() -> str:
    return DEV_USER_ID
