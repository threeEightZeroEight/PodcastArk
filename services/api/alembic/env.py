"""Alembic 环境配置：从 DATABASE_URL 读取连接，target_metadata 指向 ORM Base。

统一 import 根为**仓库根**（`services.api.app...`），与测试一致；
显式将仓库根加入 sys.path，使 alembic 无论从何处调用都能导入 ORM 模型。
"""
from logging.config import fileConfig
import os
import sys

from sqlalchemy import engine_from_config, pool

from alembic import context

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from services.api.app.db.base import Base
from services.api.app import models  # noqa: F401  注册 ORM 表到 Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    # 优先使用调用方注入的 url（如测试）；否则读环境变量；否则默认 MySQL。
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return configured
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    return "mysql+pymysql://podcastark:podcastark@mysql:3306/podcastark"


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()