"""运行时配置（env 驱动，不引入第三方 settings 依赖）。

契约: docs/contracts.md §0（全局约定）

.env 加载是可选的：装了 ``python-dotenv``（requirements.txt 里有）就自动读
``backend/.env``；没装也不会让 import 失败（CI/部署直接用真实环境变量即可）。
优先级：**真实环境变量 > .env > 代码默认值**。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # pragma: no cover - 取决于环境是否装了 python-dotenv
    from dotenv import load_dotenv as _load_dotenv
except ImportError:  # pragma: no cover - 软依赖：没装就只读真实环境变量
    _load_dotenv = None  # type: ignore[assignment]

# backend/ 目录（config.py 在 backend/jobfit_api/ 下）
BACKEND_ROOT = Path(__file__).resolve().parents[1]

_DOTENV_LOADED = False


def load_env_file() -> bool:
    """加载 ``.env``（``override=False``：已存在的环境变量永不被覆盖）。

    * ``JOBFIT_ENV_FILE`` 可显式指定 .env 路径（部署/多环境切换用）；
    * 否则优先读 ``backend/.env``（不依赖当前工作目录），再退回 python-dotenv 的默认搜索；
    * 未安装 python-dotenv 时安静跳过，返回 False。
    """

    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return True
    if _load_dotenv is None:
        return False

    explicit = os.environ.get("JOBFIT_ENV_FILE")
    default_path = BACKEND_ROOT / ".env"
    if explicit:
        _load_dotenv(dotenv_path=explicit, override=False)
    elif default_path.exists():
        _load_dotenv(dotenv_path=str(default_path), override=False)
    else:
        _load_dotenv(override=False)  # 找不到 .env 时是 no-op
    _DOTENV_LOADED = True
    return True

# 契约版本：响应头 X-Contract-Version 使用
CONTRACT_VERSION = "1.0.0"
APP_VERSION = "0.1.0"

# 版本号（写入 jds/matches，评测按版本隔离）
RUBRIC_VERSION = "rubric-v1.1.0"
JD_PROMPT_VERSION = "jd-extract-v1.0.0"
MATCH_PROMPT_VERSION = "match-v1.0.0"

# raw_text 长度门限（contract §3.3 / schema.sql）
MIN_RAW_TEXT = 40
MAX_RAW_TEXT = 20000

# 分页（contract §0）
PAGE_DEFAULT_LIMIT = 20
PAGE_MAX_LIMIT = 100

# 本地开发用户（AUTH_MODE=dev 时 X-Dev-User 缺省值）
DEV_USER_ID = "11111111-1111-4111-8111-111111111111"


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None and value.strip() != "":
            return value.strip()
    return None


@dataclass
class Settings:
    """后端设置。全部字段可用环境变量覆盖。"""

    database_url: str = "sqlite+pysqlite:///./jobfit.db"
    auth_mode: str = "dev"  # dev | bearer
    dev_user_id: str = DEV_USER_ID
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-chat"
    llm_timeout_s: float = 30.0
    sql_echo: bool = False

    @property
    def llm_available(self) -> bool:
        return bool(self.llm_api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        # 优先级：真实环境变量 > .env > 代码默认值（override=False，平台注入的变量永远赢）
        load_env_file()
        api_key = _env("JOBFIT_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")
        model = _env("JOBFIT_LLM_MODEL", "LLM_MODEL") or "deepseek-chat"
        base_url = _env("JOBFIT_LLM_BASE_URL", "LLM_BASE_URL") or "https://api.deepseek.com"
        db_url = (
            _env("JOBFIT_DATABASE_URL", "DATABASE_URL")
            or "sqlite+pysqlite:///./jobfit.db"
        )
        auth_mode = (_env("AUTH_MODE") or "dev").lower()
        dev_user = _env("DEV_USER_ID") or DEV_USER_ID
        echo = (_env("JOBFIT_SQL_ECHO") or "0").lower() in {"1", "true", "yes"}
        timeout = float(_env("JOBFIT_LLM_TIMEOUT_S") or "30")
        return cls(
            database_url=db_url,
            auth_mode=auth_mode,
            dev_user_id=dev_user,
            llm_api_key=api_key,
            llm_base_url=base_url,
            llm_model=model,
            llm_timeout_s=timeout,
            sql_echo=echo,
        )


def get_settings() -> Settings:
    """进程级设置（测试可构造 Settings 直接注入 create_app）。"""

    return Settings.from_env()
