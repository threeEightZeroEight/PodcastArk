"""数据库 Engine / sessionmaker 工厂（OP-012）。

- 从 `DATABASE_URL` 构建 SQLAlchemy `Engine` 与 `sessionmaker`；**缺失即 fail fast、不回退默认库**。
- `Engine`/`sessionmaker` 在进程生命周期内复用；**任务会话与事务仍由 `WorkerRunner` 管理**
  （`session_factory()` 每次返回一个新 `Session`，Runner 内部按 phase 开关事务）。
"""
from __future__ import annotations

import os
from typing import Callable, Dict, Optional, Tuple

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

SessionFactory = Callable[[], Session]


def create_db_engine(database_url: str, *, echo: bool = False) -> Engine:
    """按 URL 创建 Engine；**空 URL 拒绝创建**（不静默回退默认库）。"""
    if not database_url:
        raise ValueError("DATABASE_URL 未配置：拒绝创建数据库 Engine（不回退默认库）")
    # pool_pre_ping 处理连接失效；不在 connect 时抢跑，交给实际使用。
    return create_engine(database_url, echo=echo, pool_pre_ping=True, future=True)


def make_session_factory(engine: Engine) -> SessionFactory:
    """创建 sessionmaker（返回 `Session` 工厂）。"""
    return sessionmaker(bind=engine, class_=Session)


def session_factory_from_env(
    env: Optional[Dict[str, str]] = None,
) -> Tuple[SessionFactory, Engine]:
    """从环境构建 (session_factory, engine)；缺 `DATABASE_URL` → fail fast。"""
    source = env if env is not None else os.environ
    database_url = source.get("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL 未配置：Worker 拒绝启动（不回退默认库）")
    engine = create_db_engine(database_url)
    return make_session_factory(engine), engine