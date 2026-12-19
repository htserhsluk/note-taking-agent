"""Exercise the 1.4 migration and timed history query on synthetic, in-memory data."""

import os
import time
from statistics import median, quantiles

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet


def main():
    os.environ.update(
        DATABASE_URL="sqlite://", TOKEN_KEY=Fernet.generate_key().decode()
    )
    from notes.insights import history
    from notes.store import Session, engine

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "003")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO jobs(id,video_id,parent,token,status,generation,finished,duration_sec) VALUES (?, 'example','demo','','COMPLETED',0,?,120)",
            [(str(i), i) for i in range(10000)],
        )
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        assert (
            conn.exec_driver_sql("select count(*) from jobs where elapsed=0").scalar()
            == 10000
        )
        conn.exec_driver_sql("update jobs set elapsed=60")
    with Session() as s:
        assert history(s)[0]["samples"] == 100
        times = []
        for _ in range(500):
            start = time.perf_counter()
            stats, _ = history(s)
            times.append((time.perf_counter() - start) * 1000)
            assert stats["speed"] == 2
    command.downgrade(cfg, "003")
    with engine.begin() as conn:
        assert conn.exec_driver_sql("select count(*) from jobs").scalar() == 10000
    print(
        f"History query p50 {median(times):.3f} ms, p95 {quantiles(times, n=100)[94]:.3f} ms"
    )


if __name__ == "__main__":
    main()
