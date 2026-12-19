import math
import os
from time import time
from typing import ClassVar

from cryptography.fernet import Fernet
from sqlalchemy import JSON, Boolean, Column, Float, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

url = os.environ["DATABASE_URL"]
engine = create_engine(
    url,
    pool_pre_ping=True,
    **(
        {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
        if url == "sqlite://"
        else {}
    ),
)
Session = sessionmaker(engine, expire_on_commit=False)
cipher = Fernet(os.environ["TOKEN_KEY"].encode())
Base = declarative_base()
STAGES = ["QUEUED", "TRANSCRIBING", "SUMMARIZING", "EXTRACTING_FRAMES", "PUBLISHING"]
PROGRESS = dict(zip(STAGES, [0, 10, 35, 68, 88]))


class Retry(Exception):
    def __init__(self, code, delay=0):
        self.delay = delay
        super().__init__(code)


class Fatal(Exception):
    pass


class Job(Base):
    __tablename__ = "jobs"
    id = Column(String, primary_key=True)
    video_id = Column(String, nullable=False)
    parent = Column(String, nullable=False)
    reuse_key = Column(String, index=True)
    token = Column(String, nullable=False)
    status = Column(String, default="QUEUED", nullable=False)
    video_title = Column(String)
    duration_sec = Column(Float)
    warnings = Column(JSON, default=list)
    result = Column(JSON)
    error = Column(JSON)
    payload = Column(JSON, default=dict)
    generation = Column(Integer, default=0)
    attempts = Column(Integer, default=0)
    created = Column(Float, default=time)
    due = Column(Float, default=time, index=True)
    retry_at = Column(Float)
    finished = Column(Float, index=True)

    activity = Column(Float)
    active_since = Column(Float)
    elapsed = Column(Float, default=0, nullable=False)
    paused = Column(Boolean, nullable=False, default=False)
    recover = Column(Boolean, nullable=False, default=False)
    recovery = Column(String)
    priority = Column(Integer, nullable=False, default=0)
    units = Column(Integer, nullable=False, default=0)
    total = Column(Integer, nullable=False, default=0)

    # Pause and cancellation invalidate writes from an earlier delivery, including
    # a checkpoint committed after the request returned.
    __mapper_args__: ClassVar = {
        "version_id_col": generation,
        "version_id_generator": False,
    }

    @property
    def progress(self):
        if self.status not in STAGES:
            return 100
        start = PROGRESS[self.status]
        fraction = self.units / self.total if self.total else 0
        end = next((n for n in PROGRESS.values() if n > start), 100)
        return min(end - 1, start + int((end - start) * fraction))

    def stop_clock(self, *, checkpoint_only=False):
        if self.active_since is not None:
            # A pause discards uncommitted work. The worker may already be gone.
            end = (self.activity or self.active_since) if checkpoint_only else time()
            self.elapsed = (self.elapsed or 0) + max(0, end - self.active_since)
            self.active_since = None

    def checkpoint(self, s, **changes):
        self.activity = time()
        if "audio_offset" in changes and self.duration_sec:
            self.total = math.ceil(self.duration_sec)
            self.units = min(changes["audio_offset"], self.total)
        self.payload = {**self.payload, **changes}
        s.commit()

    def warn(self, code, ts):
        item = {"code": code, "timestamp_sec": ts}
        if item not in self.warnings:
            self.warnings = [*self.warnings, item]
