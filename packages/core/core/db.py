"""Conexión a PostgreSQL (SQLAlchemy 2, psycopg 3)."""
from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import contextmanager
from functools import lru_cache
from typing import TypeVar

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from core.settings import get_settings

T = TypeVar("T")
# Lo que lanza una base de datos que no está: se reinicia, se actualiza o la red se ha cortado.
OUTAGE = (OperationalError, InterfaceError)


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    settings = get_settings()
    dsn = url or (settings.DATABASE_URL_WORKER if settings.SERVICE_ROLE.startswith("worker") and settings.DATABASE_URL_WORKER else settings.DATABASE_URL)
    return create_engine(dsn, pool_pre_ping=True, pool_size=5, max_overflow=5, future=True,
                         connect_args={"connect_timeout": 10})


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


@contextmanager
def session_scope():
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def patiently(action: Callable[[Session], T], seconds: float = 150) -> T:
    """`action` en su propia transacción, repetida mientras la base de datos no responda. Tiene que poder repetirse: si el corte
    llega durante el commit, no se sabe si se guardó. Por defecto, algo menos de lo que tarda mantenimiento en dar por muerto
    un trabajo sin latido."""
    until = time.monotonic() + seconds
    pause = 0.5
    while True:
        try:
            with session_scope() as s:
                return action(s)
        except OUTAGE:
            if time.monotonic() + pause > until:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 5)


def reset_caches() -> None:
    """Solo para pruebas: vuelve a leer la configuración de conexión."""
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
