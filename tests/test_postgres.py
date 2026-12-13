import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from notes import worker
from notes.store import Base, Job


@pytest.mark.skipif(
    os.getenv("TEST_POSTGRES") != "1", reason="Requires a Docker daemon"
)
def test_duplicate_workers(monkeypatch):
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="psycopg") as db:
        engine = create_engine(db.get_connection_url())
        monkeypatch.setattr(worker, "engine", engine)
        Base.metadata.create_all(engine)
        key = str(uuid.uuid4())
        with Session(engine) as s:
            s.add(
                Job(
                    id=key,
                    status="PUBLISHING",
                    video_id="demo",
                    parent="page",
                    token="secret",
                )
            )
            s.commit()
        calls = []
        barrier = threading.Barrier(2)

        def publish(j, s):
            j.checkpoint(s, creating=True)
            calls.append(j.id)

        def deliver(_):
            barrier.wait(timeout=10)
            worker.run(key, 0)

        monkeypatch.setattr(worker, "perform", publish)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(deliver, range(2)))
        assert calls == [key]
        engine.dispose()
