# Verification and failure handling

## Local checks

Use Python 3.13 in a virtual environment, FFmpeg on PATH, Node 22 and Docker Desktop. These checks require no provider keys. Run setup once if there is no .env yet.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/client.test.js
python -m playwright install chromium
python tests/browser.py
docker compose -p frameleaf-test -f compose.yaml -f compose.test.yaml up --build -d
```

Enable the PostgreSQL Testcontainers case with `TEST_POSTGRES=1` in the environment before pytest. Once http://127.0.0.1:18000/healthz is healthy, run `python tests/stack.py`. This intentionally kills one worker in **frameleaf-test**. Repeat with the same two-worker configuration. Stop the test project with `docker compose -p frameleaf-test -f compose.yaml -f compose.test.yaml down`.

| Check | Evidence |
| --- | --- |
| Submission, polling, 404, 409, retry budget, stale delivery | tests/test_jobs.py |
| OAuth code and refresh exchange, secret filtering | tests/test_oauth.py |
| Simultaneous delivery across database connections | tests/test_postgres.py |
| Length boundary, missing subtitles, chunk order, FFmpeg, caption pairing, 429s and page reconciliation | tests/test_media.py |
| Navigation, authorization state, popup progress and multiple jobs | tests/client.test.js and tests/browser.py |
| Worker kill, six-job burst, request spacing, text-only publication, lost response, long video and DLQ | tests/stack.py |

The browser test uses an isolated Chromium profile with local responses and a simulated sign-in. The stack test uses actual PostgreSQL, RabbitMQ, Redis, Celery and FFmpeg with local provider fixtures mounted only in the test workers. Never use the fixture override for a real deployment.

## Delivery semantics

A PostgreSQL row stores job state and a due time for dispatch. The relay locks due rows, publishes persistent messages with broker confirms and clears the due time. Failed dispatch leaves the row eligible. Each message carries a job ID and generation. A PostgreSQL advisory lock serializes workers through intermediate commits. Only the current generation can advance. Celery acknowledges after commit, so a killed worker releases its lock and RabbitMQ can redeliver safely.

Redis grants one shared slot per provider at a time. HTTP 429 and transient failures schedule another attempt without holding a worker during backoff. Completed chunks survive retries. A frame that cannot be extracted produces a warning. No substitute image is generated.

Page creation sends the assembled blocks in one request. Before dispatch, the worker records intent and includes the job ID in the page title. A lost response triggers a search for that ID. A confirmed pre-connection failure or explicit 429 permits a fresh attempt. A crash between recording intent and sending the request, delayed indexing or a renamed page can leave the outcome uncertain. The worker routes unresolved cases to manual inspection instead of risking a duplicate. Detached uploads can expire. Keep page titles intact while processing.

## Live acceptance

1. Submit a captioned lecture near 20 minutes and one over 20 minutes. Verify the latter fails before synthesis. Compare each published frame with the player at its caption timestamp and confirm the caption explains its relevance.
2. Try a video without captions to exercise audio transcription. Check that the destination override and default both work. Close and reopen the popup to check sign-in persistence.
3. Submit six different lessons. Watch worker logs and provider usage. Compare completion latency in /metrics with the configured rate. Check for a single page per job ID.
4. Try a private video and inspect the dead queue after the retry budget. Use the isolated stack test for deterministic throttling and crash injection.

Provider availability, regional access, model quality and real latency need separate live checks.
