"""配置层测试（t10 P1）：.env 加载是软依赖，且优先级为 真实环境变量 > .env > 默认值。"""

from __future__ import annotations

from jobfit_api import config
from jobfit_api.config import Settings


def test_load_env_file_is_soft_dependency(monkeypatch) -> None:
    """没装 python-dotenv 时安静跳过（返回 False），不影响服务启动。"""

    monkeypatch.setattr(config, "_DOTENV_LOADED", False)
    monkeypatch.setattr(config, "_load_dotenv", None)
    monkeypatch.delenv("JOBFIT_ENV_FILE", raising=False)

    assert config.load_env_file() is False


def test_load_env_file_never_overrides_real_env(monkeypatch) -> None:
    """override=False：.env 不覆盖已存在的真实环境变量。"""

    calls: list[dict] = []
    monkeypatch.setattr(config, "_DOTENV_LOADED", False)
    monkeypatch.setattr(config, "_load_dotenv", lambda **kwargs: calls.append(kwargs))
    monkeypatch.delenv("JOBFIT_ENV_FILE", raising=False)

    assert config.load_env_file() is True
    assert calls and calls[0]["override"] is False


def test_load_env_file_honours_explicit_path(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(config, "_DOTENV_LOADED", False)
    monkeypatch.setattr(config, "_load_dotenv", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setenv("JOBFIT_ENV_FILE", "/tmp/jobfit-custom.env")

    assert config.load_env_file() is True
    assert calls[0]["dotenv_path"] == "/tmp/jobfit-custom.env"
    assert calls[0]["override"] is False


def test_settings_read_from_real_environment(monkeypatch) -> None:
    """真实环境变量优先于默认值（.env 不会覆盖它）。"""

    monkeypatch.setenv("JOBFIT_LLM_MODEL", "deepseek-env-model")
    monkeypatch.setenv("AUTH_MODE", "DEV")

    settings = Settings.from_env()

    assert settings.llm_model == "deepseek-env-model"
    assert settings.auth_mode == "dev"


def test_settings_defaults_are_local_friendly() -> None:
    settings = Settings()

    assert settings.auth_mode == "dev"
    assert settings.database_url.startswith("sqlite")
    assert settings.llm_base_url == "https://api.deepseek.com"
    assert settings.llm_model == "deepseek-chat"
    assert settings.llm_available is False
