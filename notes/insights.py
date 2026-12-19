"""Bounded, local queue telemetry. Never read job payloads or credentials."""

import json
import logging
import os
import subprocess
import time
from pathlib import Path
from statistics import median

from redis import Redis, RedisError
from sqlalchemy import select

from .store import STAGES, Job

KEY = "frameleaf:resources"
SUCCESS = ("COMPLETED", "COMPLETED_WITH_WARNINGS")
logger = logging.getLogger(__name__)


def history(s):
    rows = s.execute(
        select(Job.status, Job.elapsed, Job.duration_sec)
        .where(Job.finished.is_not(None))
        .order_by(Job.finished.desc())
        .limit(100)
    ).all()
    done = [r for r in rows if r.status in SUCCESS]
    measured = [
        r for r in done if r.elapsed > 0 and r.duration_sec and r.duration_sec > 0
    ]
    rate = median(r.elapsed / r.duration_sec for r in measured) if measured else None
    return {
        "completed": len(done),
        "failed": sum(r.status in ("FAILED", "DEAD_LETTERED") for r in rows),
        "samples": len(measured),
        "speed": round(1 / rate, 2) if rate else None,
        "median_seconds": round(median(r.elapsed for r in measured))
        if measured
        else None,
    }, rate


def timing(j, now, rate):
    live = j.status in STAGES and not j.paused and not (j.retry_at and j.retry_at > now)
    elapsed = (j.elapsed or 0) + (max(0, now - j.active_since) if j.active_since else 0)
    stalled = bool(live and j.activity and j.due is None and now - j.activity >= 900)
    remaining = None
    if live and not stalled and j.duration_sec and j.progress > 0:
        fraction = j.progress / 100
        forecast = rate * j.duration_sec if rate else None
        # Trust the current run more as real checkpoint counts accumulate.
        if elapsed > 0 and j.progress >= 35:
            observed = elapsed / fraction
            weight = min(0.9, fraction)
            forecast = (
                observed
                if not forecast
                else weight * observed + (1 - weight) * forecast
            )
        if forecast:
            remaining = max(1, round(forecast * (1 - fraction)))
    return {
        "elapsed_seconds": round(elapsed),
        "eta_seconds": remaining,
        "stalled": stalled,
    }


def cpu_percent(previous, current):
    if not previous or current[0] <= previous[0]:
        return None
    busy = 1 - (current[1] - previous[1]) / (current[0] - previous[0])
    return max(0, min(100, round(100 * busy)))


def capacity(sample, slots):
    pressure = any(
        (sample.get(k) or 0) >= threshold
        for k, threshold in (("cpu", 90), ("memory", 90), ("gpu", 95), ("vram", 92))
    )
    return 1 if pressure else max(1, slots)


def slots():
    return max(1, int(os.getenv("QUEUE_SLOTS", "2")))


def cache():
    return Redis.from_url(
        os.environ["REDIS_URL"], socket_timeout=0.4, socket_connect_timeout=0.4
    )


def snapshot():
    try:
        data = cache().get(KEY)
        return json.loads(data) if data else None
    except (KeyError, RedisError, ValueError):
        return None


def gpu():
    try:
        values = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            timeout=2,
            check=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, None
    utilization, memory = [], []
    for line in values:
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 3:
            continue
        busy, used, total = fields
        if busy.isdecimal() and int(busy) <= 100:
            utilization.append(int(busy))
        if used.isdecimal() and total.isdecimal() and 0 < int(total) >= int(used):
            memory.append(round(100 * int(used) / int(total)))
    return max(utilization, default=None), max(memory, default=None)


def sample(previous):
    current = None
    cpu = memory = None
    try:
        ticks = list(
            map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9])
        )
        current = sum(ticks), ticks[3] + ticks[4]
        cpu = cpu_percent(previous, current)
        mem = {
            line.split(":")[0]: int(line.split()[1])
            for line in Path("/proc/meminfo").read_text().splitlines()
        }
        memory = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]))
    except (OSError, KeyError, ValueError, IndexError, ZeroDivisionError):
        pass
    utilization, vram = gpu()
    return current, {"cpu": cpu, "memory": memory, "gpu": utilization, "vram": vram}


class Monitor:
    def __init__(self):
        self.previous = None
        self.next_sample = 0
        self.limit = slots()

    def concurrency(self):
        if (
            os.getenv("FRAMELEAF_INSIGHTS") != "1"
            or time.monotonic() < self.next_sample
        ):
            return self.limit
        self.next_sample = time.monotonic() + 10
        self.previous, readings = sample(self.previous)
        self.limit = capacity(readings, slots())
        try:
            cache().set(
                KEY,
                json.dumps({**readings, "slots": slots(), "capacity": self.limit}),
                ex=30,
            )
        except (KeyError, RedisError):
            logger.debug("Resource dashboard temporarily unavailable")
        return self.limit
