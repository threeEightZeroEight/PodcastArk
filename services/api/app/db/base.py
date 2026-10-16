"""SQLAlchemy DeclarativeBase，供 ORM 模型与 Alembic 共用。"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass