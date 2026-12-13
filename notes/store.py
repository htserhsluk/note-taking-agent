import os
from time import time

from cryptography.fernet import Fernet
from sqlalchemy import JSON, Column, Float, Integer, String, create_engine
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
    finished = Column(Float)

    def checkpoint(self, s, **changes):
        self.payload = {**self.payload, **changes}
        s.commit()

    def warn(self, code, ts):
        item = {"code": code, "timestamp_sec": ts}
        if item not in self.warnings:
            self.warnings = [*self.warnings, item]
