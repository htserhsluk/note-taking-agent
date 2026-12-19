# Frameleaf 1.5.0

[Watch the 15-second walkthrough](library.mp4) · [Upgrade instructions](deployment.md#upgrade-to-15) · [Test guide](verification.md)

## Reading the Library

The heading counts this Chrome profile’s saved videos. **Processing overview** covers the last 100 finished jobs on this gateway. A cancelled job takes a place in that window but counts toward neither total. Completed includes warnings. Failed includes exhausted retries.

Median time measures active worker seconds for timed completions with a known duration. Speed is the reciprocal of the median processing-time to video-duration ratio. At 4×, a typical minute of processing covers four minutes of video. An empty sample displays a dash. Old records contribute counts only.

Progress follows stage boundaries at 0%, 10%, 35%, 68% and 88%, with measured audio, section, frame and upload counts inside stages. The ETA starts with historical speed. From 35% onward it weights the current run more heavily as progress increases. It estimates remaining processing time, excluding time waiting for a worker. A first run can show a percentage before a time estimate. A long transcription or slow provider can change the estimate substantially.

Choose **Stalled** for dispatched jobs without a checkpoint or stage update in 15 minutes. Pauses, queued work awaiting dispatch and scheduled backoff are excluded. A long operation can trigger the warning. Inspect worker health and recent logs before intervening. The warning never replays a publication. Pausing or redelivering a stage preserves measured time through the last checkpoint and excludes the unknown interval after it.

## System layout

```mermaid
flowchart LR
    Y[YouTube player] --> C[Chrome extension]
    C --> G[FastAPI gateway]
    G --> P[(PostgreSQL jobs)]
    P --> R[Relay]
    R --> Q[RabbitMQ]
    Q --> W[Celery workers]
    W --> P
    W --> N[Notion]
    W --> L[Local models]
    G --> S[(Study database)]
    G --> L
    H[Linux and NVIDIA counters] --> R
    R --> D[(Redis sample)]
    D --> G
```

```mermaid
sequenceDiagram
    participant R as Relay
    participant P as Job store
    participant W as Worker
    participant C as Chrome
    R->>R: Sample available resources
    R->>P: Check capacity and claim highest priority stage
    R->>W: Deliver through RabbitMQ
    W->>P: Record start and checkpoints
    C->>P: Poll through gateway for status and ETA
    W->>P: Save result and stop clock
    C->>P: Refresh job
    opt Alerts enabled and newly completed
        C->>C: Display generic desktop notification
    end
```

## Resource controls

The free relay samples about every 10 seconds. The Library refreshes its overview every 15 seconds. Redis samples expire in 30 seconds. CPU and memory describe the Linux environment visible to Docker. Windows Task Manager may report different values. The first CPU reading requires two samples. GPU readings use NVIDIA utility access in the GPU overlay and take the highest available utilization and memory percentages across devices. Missing readings display N/A.

At CPU or RAM ≥90%, GPU ≥95% or GPU memory ≥92%, the relay admits at most one in-flight stage. Current work finishes normally. A later sample below all thresholds restores the configured capacity. Missing counters have no vote. The default ceiling is two. Capacity describes the scheduling limit, not a count of healthy workers. Run a single relay. If monitoring disappears, check the relay and Redis and verify that the free overlay is running. Use the CPU launcher option when NVIDIA support is unavailable.

## Privacy and reliability review

- Keep the free gateway on loopback. Its aggregate endpoint is unauthenticated, spans the gateway and returns no titles, tokens, job IDs or note contents. The HTTP response disables caching. Leaving the free overlay off disables this route and cross-job ETA history by default.
- Completion alerts start off. Enabling them requests [optional Chrome permission](https://developer.chrome.com/docs/extensions/reference/api/permissions). A [Chrome alarm](https://developer.chrome.com/docs/extensions/reference/api/alarms) checks unfinished, unpaused jobs in groups of five about once a minute while Chrome runs. Sleeping devices can delay checks. Turning alerts off clears the alarm. [Notifications](https://developer.chrome.com/docs/extensions/reference/api/notifications) omit titles, links and credentials. Chrome and OS settings control delivery.
- Job polling uses the existing extension worker and per-job locks. Controls still require the saved key. Monitoring adds no third-party collection service. The deployment guide explains checkpoint retention and credentials. This review covered the release changes and automated regressions. It does not certify public multi-user hosting.

## Reproducing checks

Run `python -m tools.benchmark` in the development environment. It creates an in-memory SQLite database at revision 003, inserts 10,000 synthetic jobs, upgrades to 004, checks 500 warm history reads and rolls back. Both directions preserve the row count. One local run measured 0.394 ms median and 0.488 ms p95 for the indexed 100-row history query. Those figures exclude network, inference, queue and PostgreSQL latency.

Run `python tools/demo.py` with Playwright Chromium and FFmpeg installed to regenerate the images and video from temporary sample data. No Notion account is required. To check live alerts, enable them in the Library, queue a short video, close the Library and popup, and keep Chrome running. Check that the alert contains no title and that reopening the Library does not repeat it. Disable alerts to stop background checks.
