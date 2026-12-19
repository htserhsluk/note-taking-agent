import logging
import os
import time

from celery import Celery
from kombu import Queue
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import load_only
from sqlalchemy.orm.exc import StaleDataError

from . import insights
from .store import STAGES, Fatal, Job, Retry, Session, engine

logger = logging.getLogger(__name__)
celery = Celery("notes", broker=os.environ["BROKER_URL"])
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    task_default_queue="stages",
    task_queues=(Queue("stages", durable=True), Queue("dead", durable=True)),
    broker_transport_options={"confirm_publish": True},
    broker_connection_timeout=3,
)
limit = max(1, int(os.getenv("MAX_ATTEMPTS", "5")))
base = float(os.getenv("BACKOFF_SECONDS", "2"))
cap = float(os.getenv("MAX_BACKOFF", "30"))


def perform(j, s):
    from .media import extract, summarize, transcribe
    from .notion import publish

    [transcribe, summarize, extract, publish][STAGES.index(j.status) - 1](j, s)


def advance(j, s):
    now = time.time
    j.retry_at = None
    try:
        if j.status != "QUEUED":
            perform(j, s)
        if j.status == "PUBLISHING":
            j.status = "COMPLETED_WITH_WARNINGS" if j.warnings else "COMPLETED"
        else:
            j.status = STAGES[STAGES.index(j.status) + 1]
        j.units = j.total = 0
        j.attempts = 0
        j.due = now()
    except StaleDataError:
        raise
    except Exception as exc:  # noqa: BLE001 - Classify provider failures without logging request data.
        known = isinstance(exc, (Retry, Fatal))
        code = str(exc) if known else "PROCESSING_ERROR"
        logger.warning(
            "job=%s stage=%s code=%s kind=%s", j.id, j.status, code, type(exc).__name__
        )
        j.attempts += 1
        if (
            j.recover
            and not isinstance(exc, Fatal)
            and j.attempts >= limit
            and j.status != "PUBLISHING"
            and (
                j.payload.get("audio_offset")
                or j.payload.get("cues")
                or j.payload.get("sections")
            )
        ):
            j.paused = True
            j.recovery = code
            if isinstance(exc, Retry) and exc.delay > 0:
                j.retry_at = now() + exc.delay
            j.due = None
        elif isinstance(exc, Fatal) or j.attempts >= limit:
            j.error = {"code": code, "stage": j.status}
            j.status = "FAILED" if isinstance(exc, Fatal) else "DEAD_LETTERED"
            j.due = now()
        else:
            delay = max(
                getattr(exc, "delay", 0), min(cap, base * 2 ** (j.attempts - 1))
            )
            j.retry_at = j.due = now() + delay
    if j.status not in STAGES:
        j.token = ""
        j.payload = {}
        j.finished = now()
        if j.status != "DEAD_LETTERED":
            j.due = None
    j.stop_clock()
    j.activity = now()
    j.generation += 1
    s.commit()


def run(key, generation):
    # Session lock spans intermediate commits and dies with the database connection.
    with engine.connect() as conn, DbSession(conn, expire_on_commit=False) as s:
        pg = conn.dialect.name == "postgresql"
        if pg:
            s.execute(
                text("select pg_advisory_lock(hashtextextended(:id,0))"), {"id": key}
            )
        try:
            j = s.get(Job, key)
            if j and not j.paused and j.generation == generation and j.status in STAGES:
                # A redelivery proves only the time up to the last checkpoint.
                if j.active_since is not None and j.activity is not None:
                    j.elapsed += max(0, j.activity - j.active_since)
                j.active_since = j.activity = time.time()
                s.commit()
                advance(j, s)
        except StaleDataError:
            # A control request won the race. Its newer generation owns the job.
            s.rollback()
        finally:
            s.rollback()
            if pg:
                s.execute(
                    text("select pg_advisory_unlock(hashtextextended(:id,0))"),
                    {"id": key},
                )
                s.commit()


@celery.task(name="notes.stage", bind=True)
def stage(self, key, generation):
    try:
        run(key, generation)
    except Exception as exc:  # noqa: BLE001 - Requeue uncommitted stages after infrastructure failures.
        from celery.exceptions import Reject

        raise Reject(type(exc).__name__, requeue=True) from None


def dispatch(capacity=None):
    with Session.begin() as s:
        # Keep waiting jobs in Postgres so reprioritization still works when
        # both workers are occupied. RabbitMQ owns only the in-flight stages.
        active = s.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status.in_(STAGES), Job.due.is_(None), Job.paused.is_(False))
        )
        allowed = (
            ["DEAD_LETTERED"]
            if active >= (capacity or insights.slots())
            else [*STAGES, "DEAD_LETTERED"]
        )
        j = s.scalar(
            select(Job)
            .options(
                load_only(
                    Job.id, Job.status, Job.due, Job.generation, Job.video_id, Job.error
                )
            )
            .where(
                Job.due <= time.time(), Job.paused.is_(False), Job.status.in_(allowed)
            )
            .order_by(Job.priority.desc(), Job.due, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not j:
            return False
        if j.status == "DEAD_LETTERED":
            celery.send_task(
                "notes.inspect", args=[j.id, j.video_id, j.error], queue="dead"
            )
        else:
            j.activity = time.time()
            stage.apply_async(args=[j.id, j.generation], queue="stages")
        j.due = None
        return True


if __name__ == "__main__":
    monitor = insights.Monitor()
    while True:
        try:
            if not dispatch(monitor.concurrency()):
                time.sleep(0.2)
        except Exception as exc:  # noqa: BLE001 - Keep the outbox alive during service restarts.
            logger.error("Outbox unavailable: %s", type(exc).__name__)
            time.sleep(2)
