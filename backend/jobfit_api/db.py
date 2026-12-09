"""数据库引擎 / 会话 / 建表。

运行时以模型为准（captain 方言决策），生产环境可用 ``JOBFIT_DATABASE_URL`` 指向
Postgres；``db/schema.sql`` 只作为 Postgres 参考 DDL，不在运行时执行。
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from jobfit_api.models import Base


def build_engine(database_url: str, *, echo: bool = False) -> Engine:
    """构造引擎；SQLite 内存库用 StaticPool 保证同一连接。"""

    kwargs: dict[str, object] = {"echo": echo, "future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in database_url:
            kwargs["poolclass"] = StaticPool
    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragma(dbapi_connection, _record):  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def create_all(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_engine(database_url: str, *, echo: bool = False) -> tuple[Engine, sessionmaker[Session]]:
    engine = build_engine(database_url, echo=echo)
    create_all(engine)
    return engine, build_session_factory(engine)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """脚本/测试用的事务作用域。"""

    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
