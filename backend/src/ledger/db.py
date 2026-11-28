from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ledger.config import settings

_ENGINE_OPTIONS = {"future": True, "pool_pre_ping": True}

engine = create_engine(settings.database_url, **_ENGINE_OPTIONS)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def rebind_engine(url: str) -> None:
    """Point `engine` and every later `SessionLocal()` at another database.

    The engine is built from settings at import time; the desktop app only learns
    its private cluster's port afterwards.
    """
    global engine
    old = engine
    engine = create_engine(url, **_ENGINE_OPTIONS)
    SessionLocal.configure(bind=engine)
    old.dispose()
