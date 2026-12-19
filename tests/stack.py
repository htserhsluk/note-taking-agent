import hashlib

"""Run only against the isolated frameleaf-test Compose project."""

import json
import subprocess
import time
import uuid
from itertools import pairwise
from urllib.request import Request, urlopen

base = "http://127.0.0.1:18000"
compose = [
    "docker",
    "compose",
    "-p",
    "frameleaf-test",
    "-f",
    "compose.yaml",
    "-f",
    "compose.test.yaml",
]


def command(*args):
    return subprocess.check_output(compose + list(args), text=True).strip()


def redis(*args):
    return command("exec", "-T", "redis", "redis-cli", "--raw", *args)


def http(path, payload=None):
    with urlopen(
        Request(
            base + path,
            data=json.dumps(payload).encode() if payload else None,
            headers={"Content-Type": "application/json"},
        ),
        timeout=10,
    ) as r:
        return json.load(r)


def submit(name, token="fixture"):
    return http(
        "/jobs",
        {
            "notion_token": token,
            "notion_parent_id": str(uuid.uuid4()),
            "youtube_url": "https://youtu.be/" + name.ljust(11, "0"),
        },
    )["job_id"]


def wait(fn, timeout=85):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        value = fn()
        if value:
            return value
        time.sleep(0.4)
    raise AssertionError("Timed out waiting for " + str(fn))


def outcome(key, expected):
    def terminal():
        j = http("/jobs/" + key)
        return j if j["error"] or j["result"] else None

    job = wait(terminal)
    print(key, job["status"], flush=True)
    assert job["status"] == expected, job
    if job["result"]:
        assert (
            redis("get", "posted:" + hashlib.sha256(key.encode()).hexdigest()[:16])
            == "1"
        )


def queue_controls():
    jobs = http(
        "/jobs/batch",
        {
            "videos": ["hold0000001", "hold0000002", "third000003"],
            "notion_token": "fixture",
            "notion_parent_id": str(uuid.uuid4()),
        },
    )["jobs"]

    def control(job, action):
        return http(
            "/jobs/" + job["job_id"] + "/control",
            {"action": action, "control_key": job["control_key"]},
        )

    # Pause and cancel while the workers are inside a provider call.
    a, b, c = jobs
    try:
        for item in (a, b):
            wait(lambda item=item: redis("get", "waiting:" + item["job_id"]))
        assert control(a, "pause")["paused"]
        assert control(b, "cancel")["status"] == "CANCELLED"
        assert control(c, "prioritize")["priority"] == 1
    finally:
        for item in (a, b):
            redis("rpush", "release:" + item["job_id"], "go", "go")
    assert not control(a, "resume")["paused"]
    outcome(a["job_id"], "COMPLETED")
    outcome(c["job_id"], "COMPLETED")
    outcome(b["job_id"], "CANCELLED")
    assert not redis(
        "get", "posted:" + hashlib.sha256(b["job_id"].encode()).hexdigest()[:16]
    )
    print("In-flight pause, resume, priority and cancellation passed", flush=True)


if __name__ == "__main__":
    assert http("/healthz") == {"status": "ok"}
    redis("del", "limited", "requests")
    key = submit("kill")
    wait(lambda: http("/jobs/" + key)["retry_at"])
    hostname = wait(lambda: redis("get", "locked:" + key))
    workers = command("ps", "-q", "worker").splitlines()
    assert len(workers) == 2
    victim = next(w for w in workers if w.startswith(hostname))
    subprocess.run(["docker", "kill", victim], check=True)
    outcome(key, "COMPLETED")
    command("up", "-d", "--no-deps", "worker")
    batch = [submit(str(i)) for i in range(6)]
    edge = [
        (submit("broken"), "COMPLETED_WITH_WARNINGS"),
        (submit("private"), "DEAD_LETTERED"),
        (submit("long"), "COMPLETED"),
        (submit("lost", "uncertain"), "COMPLETED"),
    ]
    for k in batch:
        outcome(k, "COMPLETED")
    for k, status in edge:
        outcome(k, status)
    queue_controls()
    times = list(map(float, redis("lrange", "requests", "0", "-1").splitlines()))
    assert len(times) >= 10 and min(b - a for a, b in pairwise(times)) > 0.45, times
    queues = command(
        "exec", "-T", "broker", "rabbitmqctl", "list_queues", "name", "messages_ready"
    )
    assert any(
        row.split()[0] == "dead" and int(row.split()[1]) > 0
        for row in queues.splitlines()
        if row.startswith("dead")
    )
    print(
        "Crash recovery, throttling, burst, DLQ, duration, partial success and lost response passed"
    )
