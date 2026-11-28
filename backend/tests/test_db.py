import ledger.db as db
from ledger.db import SessionLocal

OTHER_URL = "postgresql+psycopg://someone:secret@127.0.0.1:65000/elsewhere"


def test_rebind_engine_routes_sessions_to_the_new_url():
    original = db.engine
    try:
        db.rebind_engine(OTHER_URL)
        assert db.engine is not original
        with SessionLocal() as session:
            bind = session.get_bind()
        assert bind is db.engine
        assert bind.url.render_as_string(hide_password=False) == OTHER_URL
        assert bind.pool._pre_ping  # same options as the import-time engine
    finally:
        rebound = db.engine
        SessionLocal.configure(bind=original)
        db.engine = original
        if rebound is not original:
            rebound.dispose()
    with SessionLocal() as session:
        assert session.get_bind() is original
