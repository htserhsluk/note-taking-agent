import math
import os
import time

import httpx
from redis import Redis

from .store import Fatal, Retry


def pace(provider):
    # Atomic one-slot bucket. Waiters contend again rather than reserving stale slots.
    rpm = int(
        os.getenv(
            provider.upper() + "_RPM",
            {"llm": 10, "youtube": 60, "notion": 150}[provider],
        )
    )
    redis = Redis.from_url(
        os.environ["REDIS_URL"], socket_timeout=4, socket_connect_timeout=4
    )
    while True:
        wait = redis.eval(
            """
        if redis.call('SET',KEYS[1],1,'NX','PX',ARGV[1]) then return 0 end
        return math.max(1,redis.call('PTTL',KEYS[1]))
        """,
            1,
            "pace:" + provider,
            math.ceil(60000 / rpm),
        )
        if not wait:
            return
        time.sleep(wait / 1000)


def request(provider, method, url, before_send=None, **kwargs):
    pace(provider)
    if before_send:
        before_send()
    try:
        timeout = float(os.getenv("LLM_TIMEOUT", "100")) if provider == "llm" else 100
        response = httpx.request(method, url, timeout=timeout, **kwargs)
    except (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout):
        raise Retry(provider.upper() + "_NOT_SENT") from None
    except httpx.HTTPError:
        raise Retry(provider.upper() + "_NETWORK") from None
    status = response.status_code
    if status == 429:
        try:
            delay = int(response.headers.get("Retry-After", "0"))
        except ValueError:
            delay = 0
        raise Retry(provider.upper() + "_RATE_LIMIT", delay)
    if status >= 500 or status in (408, 409):
        raise Retry(provider.upper() + "_UNAVAILABLE")
    if status >= 400:
        if provider == "youtube":
            raise Retry("VIDEO_UNAVAILABLE")
        raise Fatal(provider.upper() + "_" + str(status))
    return response
