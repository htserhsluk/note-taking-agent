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

Page creation sends the assembled blocks in one request. Before dispatch, the worker records intent and adds the first 16 hex digits of the SHA-256 hash of the job ID beside the source link. A lost response triggers a title search and a check of the destination and reference in the first block. The search scans up to three pages of results. Earlier jobs still use the original job ID suffix. A confirmed pre-connection failure or explicit 429 permits a fresh attempt. A crash between recording intent and sending the request, delayed indexing or a renamed page can leave the outcome uncertain. The worker routes unresolved cases to manual inspection instead of risking a duplicate. Detached uploads can expire. Keep page titles and source lines intact while processing.

## Live acceptance

1. Submit a short lecture and a multi-hour recording. Verify the last section is represented. Compare each published frame with the player at its caption timestamp and confirm the caption explains its relevance.
2. Try a video without captions to exercise audio transcription. Check that the destination override and default both work. Close and reopen the popup to check sign-in persistence.
3. Submit six different lessons. Watch worker logs and provider usage. Compare completion latency in /metrics with the configured rate. Check for a single page per job ID.
4. Try a private video and inspect the dead queue after the retry budget. Use the isolated stack test for deterministic throttling and crash injection.

Provider availability, regional access, model quality and real latency need separate live checks.

## Release acceptance matrix

| Area | How to verify | Expected outcome |
| --- | --- | --- |
| Chrome and OAuth | tests/browser.py, tests/client.test.js, tests/test_oauth.py | Navigate between lectures, preserve sign-in, keep finished links focused during polling, show progress, retries and warnings |
| Gateway and storage | tests/test_jobs.py, tests/test_postgres.py | 202 and Location, 4xx validation, stable polling, 404 unknown, 409 pending results, serialized delivery and encrypted pending credentials |
| Transcript and synthesis | tests/test_media.py | Accept finite durations through 24-hour test cases, fall back on missing captions, retain Hindi and Hinglish cue order across interrupted chunks |
| Images and publishing | tests/test_media.py | Seek actual JPEG frames, reject bad times and missing captions, preserve fractional timestamps and reconcile same-title pages |
| Worker pool | tests/stack.py | Two independent workers, late acknowledgement, worker kill and redelivery, paced burst, all frames missing, lost response and bounded dead letters |
| Startup | tests/test_start.py and launcher | Keep existing settings, support CPU or GPU and wait for the gateway |
| Delivery | python tools/package.py | Manifest at ZIP root, no server configuration secrets or reference documents |

Deterministic fixtures establish boundary behavior and recovery. Assess the quality of translations, the match between captions and visuals, and long-video latency separately on real content. Duration fixtures do not measure real processing speed.

To regenerate the sample screenshots, set `CAPTURE_DEMO=1` and run `python tests/browser.py`. Encode the sequence with `ffmpeg -framerate 2/3 -i docs/demo/%d.png -vf fps=24,format=yuv420p -c:v libx264 -crf 15 -movflags +faststart docs/demo.mp4`.

## Library and long recording checks

- Run `python -m pytest tests/test_library.py tests/test_visual.py tests/test_jobs.py tests/test_media.py`. The fixtures cover unavailable exports, page access, ZIP contents, style isolation, duplicate regeneration, segment recovery, slide quality and the final cue of a long recording.
- Run `python tests/browser.py` to exercise navigation, keyboard focus, library filters, Markdown downloads, playlist submission and polling past a missing job using local responses.
- For a live run compare captions with the original frames, inspect the first and last sections and measure processing time separately from video duration. Exercise the five-minute fallback with captionless audio. A finite source duration does not guarantee a successful download or that a very large outline will fit in one Notion request.

## Study tools

With `TEST_POSTGRES=1`, `python -m pytest tests/test_study.py` starts an isolated pgvector database for a retrieval and erasure test. Unit tests cover revoked page access, absent evidence and invalid source identifiers. The Chromium test uses simulated replies to exercise the selection, indexing, timestamp links, review, multiple-choice practice and clearing controls.

To check the live models, index a saved lecture and search for a paraphrase of a known fact. Verify the answer and open its source. Try a topic absent from the lecture. Refresh after editing in Notion. Clear the local study data and confirm search no longer returns the excerpt.

Select a transcript retention period and refresh. Find an exact term from the spoken lecture, then ask a follow-up. Confirm that New chat clears the thread. Try each quiz difficulty and check the explanation against its source. Refresh with Notes only and verify transcript-only passages disappear. Generate a fresh video note with a diagram and compare the on-screen description with the screenshot.


## Queue controls

Submit several videos, wait for confirmation and close the Library. Reopen it and pause a video before publication. Confirm progress stops, prioritize a waiting job, then resume the paused one. Cancel a different job and verify it appears under Cancelled. The isolated stack suite blocks two fixture requests while pausing and cancelling, then checks the resulting Notion publication counts. The Chromium suite checks batch submission, pause and resume with mock requests.
