# Frameleaf

Turn a YouTube lesson into a Notion page from the Chrome player. Each page includes a source link, section headings, bullet notes and captioned frames cut directly from the video. Recorded videos have **no fixed duration cutoff**. Live streams and recordings without a known duration are unsupported.

**1.5.1 · Popup on/off switch** — [Library walkthrough](docs/library.mp4) · [Release notes and architecture](docs/release-1.5.md)

Open the Library to track remaining time, spot stalled work and see how quickly your machine processes lectures. Enable **Completion alerts** for private desktop notifications. The free local profile adjusts the queue to CPU, RAM and available NVIDIA readings.

[![Library with sample processing times and worker capacity](docs/library.png)](docs/library.mp4)

[Watch the 10-second popup demo](docs/demo.mp4) · [Verification guide](docs/verification.md) · [Deployment](docs/deployment.md)

<img src="docs/demo/0.png" alt="Connect Notion in Frameleaf" width="30%"> <img src="docs/demo/3.png" alt="Summarizing one video while another is ready" width="30%"> <img src="docs/demo/6.png" alt="Two completed jobs with links to Notion" width="30%">

The demo captures the actual extension with sample job responses and accelerated timing.

## Turn Frameleaf on or off

Click the Frameleaf toolbar icon and use **Extension status**. Off removes Take Notes from open YouTube players, blocks new submissions and pauses the Library, polling and completion alerts. Queued jobs keep running on the server. Your notes, Notion connection and alert preference stay saved. Switch back on in the same popup. The setting persists across Chrome restarts and defaults to On.

After upgrading the unpacked extension, reload it once in Chrome and refresh existing YouTube tabs. Subsequent toggles take effect without a refresh.

## Run locally for free

Install Python 3.13 and Docker Desktop with Linux containers and Compose 2.30+. Start Docker Desktop for initial setup. Run commands from the repository root. Allow several GB for images and model weights.

1. Run `python tools/setup.py` once to create a private `.env`. Keep the generated encryption key stable while jobs are pending. Skip this step if you already have a configured file.
2. In Chrome, open `chrome://extensions`, enable Developer mode, choose **Load unpacked** and select the **extension** folder. Pin Frameleaf. Copy the OAuth redirect URL from **Settings**.
3. Create a private destination page in Notion. Register an [OAuth connection](https://www.notion.so/profile/integrations) for your workspace with **Read content** and **Insert content**. Register the exact redirect URL including its trailing slash. Fill in `NOTION_CLIENT_ID`, `NOTION_CLIENT_SECRET`, `NOTION_REDIRECT_URI` and `NOTION_PARENT_ID` in `.env`. Use the page UUID at the end of its link. Keep the secret on the server.
4. Double-click **Start Frameleaf.cmd** on Windows or run `python tools/start.py`. The first launch builds the services and downloads Qwen 2.5 3B and Whisper base. Later launches reuse them. NVIDIA acceleration is selected when nvidia-smi detects a GPU. Use `python tools/start.py --cpu` if Docker lacks GPU support. Run `python tools/start.py --rebuild` after updating backend code.
5. Check [gateway health](http://127.0.0.1:8000/healthz) for database, broker and Redis connectivity. Open Frameleaf, click **Connect Notion**, and grant access only to your destination. Open or refresh a YouTube watch page, click **Take Notes** and follow progress in Frameleaf. **View in Notion** opens the result.

The free profile runs transcription and synthesis locally. Leave the model settings alone. YouTube, Notion and the initial downloads need Internet access. For a hosted provider instead, configure the model variables below and run `docker compose -f compose.yaml up -d --build`. Hosted calls may incur charges.

## Use the library

Open **Frameleaf → Library** in Chrome. The dashboard shares the popup's local history and Notion connection. **Queue selected** submits up to 50 videos in one request. Once the queue confirmation appears you can close the Library or Chrome. Leave Docker running while the jobs process.

- **Note style** in Settings applies to new videos and playlist submissions. Choose concise notes, a detailed explanation, revision questions or interview practice. Save the setting before submitting.
- **Playlist preview** accepts a public YouTube link with a playlist ID. Check the titles, deselect any videos to skip and queue the selection. Use **Next 50** for the next group. Retrying a failed job uses the current settings.
- **Library** searches titles and video IDs. Filter by saved, in progress or failed. The total time reflects the duration of saved recordings, including separate copies.
- **Export** reads the latest text and captions from the top-level blocks of up to 20 selected Notion pages using the current connection. Choose Markdown for one document, ZIP for separate Markdown files, or **Print / PDF** and select Save as PDF. Images stay in Notion. The export includes the source and page links. Clearing finished jobs also removes their library entries from this browser.

For upgrades from an earlier version, wait for pending jobs to finish, run `python tools/start.py --rebuild` and reload Frameleaf at `chrome://extensions`. Refresh open YouTube tabs. Database migrations run during startup. Existing jobs without a reuse key remain in history but cannot be matched automatically.

## Manage the queue

Open **Library** to see each job's current stage. The percentage estimates overall progress using stage weights. Counts show seconds of audio transcribed, sections summarized, frame candidates processed or images uploaded. Caption retrieval, downloads and individual model calls can take time between updates.

- **Pause** keeps completed checkpoints. **Resume** restarts from the last saved checkpoint. A provider call already in progress may finish and its unfinished unit may run again. Temporary audio or video may need downloading again.
- **Prioritize** moves the job ahead of other waiting work at the next available worker slot. **Normal priority** restores the usual order. Running calls continue and rate limits still apply.
- **Cancel** discards the job's saved work and credential after confirmation. Controls lock when publishing starts to protect a possible Notion write.
- **Interrupted** means the extension job exhausted automatic retries with recoverable work before publishing. Fix the connection and choose **Resume** or cancel the job to discard it. Failed jobs without checkpoints and terminal failures use **Retry** to make a fresh submission.

Filter by **Paused** to find both manually paused and interrupted work. Paused jobs retain their checkpoint and encrypted Notion credential until resumed or cancelled. Cancel unwanted jobs before removing the extension. Existing jobs from earlier releases lack a browser control key. Re-submitting a matching active job retrieves it.

## Study a lecture

Select up to 20 saved lectures in **Library** and open **Study**. These tools use the free local profile. The first installation downloads the all-minilm embedding model and a separate PostgreSQL image with pgvector. Start the updated gateway before using the new controls.

1. Click **Index / refresh** to copy the current Notion text and captions into the local study database. Refresh after editing your pages. **Notes only** is the default. Pick a retention period to add the timestamped transcript for 1 to 365 days. This fetches YouTube captions again or downloads audio for local transcription. Leave the tab open. Long lectures can take a while. Refresh with **Notes only** to remove transcripts for the selected lectures.
2. Type a topic and choose **Search** to combine exact matches, full-text search and semantic similarity. Choose **Ask** to see an extract from a supporting source. Ask follow-ups in the same tab. **New chat** clears the thread. A timestamp opens the source video. Untimed excerpts link to Notion. If the notes lack evidence, try a narrower question or another selection.
3. Choose **Flashcards** to fill in a missing term and reveal the source. **Again** schedules a ten-minute retry. **Got it** advances the interval through 1, 3, 7, 14, 30 and 60 days. Return to the same selection to review due cards.
4. **Quiz** offers recall, concept and application questions with evidence and source links. A second local pass tries to solve each question with shuffled choices and no answer key. Only matching answers are kept. The explanation quotes the original source. If no questions pass, practice uses missing terms. Scores apply to the current practice set. Quizzes leave the flashcard schedule unchanged.
5. **Clear study data** removes the entire local index and schedule for this Chrome profile. It keeps your jobs and Notion pages. Clear study data before uninstalling or resetting the browser profile.

Search works on the indexed snapshot. The model can make mistakes, especially on short or non-English passages. Check its cited text. Internet access is needed to confirm Notion permissions. Model inference and vector search stay on your machine.

## Long lectures and repeat submissions

When captions are unavailable, workers transcribe five-minute audio segments, checkpoint the cue list and translate segment times back to the original video clock. A retry may download the source again. Leave enough temporary disk space for the recording. Longer videos take more time and can encounter provider, broker or Notion request limits.

Short fragments are grouped within eight seconds for the summary prompt. The original transcript times remain intact. Frame decoding overlaps one vision request at a time. Refreshing the study index reuses embeddings for unchanged text in the same browser profile and job. Refreshing transcripts still retrieves the current source.

Frameleaf samples up to 40 visual suggestions across a recording. OpenCV compares grayscale previews to reject near-duplicates, blank images and low-detail frames. If a cue falls on a transition, the worker tries nearby frames within one second and records the actual capture time. Only the original FFmpeg JPEG is uploaded. Sparse slides may be skipped. Long outlines are packed into fewer blocks to reserve space for images.

Matching submissions reuse the latest running or completed job for the same video, style, Notion token and destination. Token rotation starts a new cache scope. Enable **Regenerate** in Settings to create a fresh page after completion, including when an earlier page was deleted. Simultaneous clicks still share an active job.

## How a lecture becomes a page

```mermaid
flowchart LR
    C[Chrome extension] -->|submit and poll| G[FastAPI gateway]
    G --> D[(PostgreSQL jobs)]
    D --> R[Outbox relay]
    R --> Q[RabbitMQ]
    Q --> W[Celery workers × 2]
    W -->|checkpoints| D
    W --> P[(Redis rate limits)]
    W --> Y[YouTube and FFmpeg]
    W --> M[Ollama and Whisper]
    W --> N[Notion]
    R --> L[Dead letters]
```

The gateway at `http://127.0.0.1:8000` returns immediately after recording a job. Workers use timestamped captions or transcribe the audio, summarize chunks in order, capture real frames and publish one page. The model writes English notes and suggests visuals from transcript cues. The free profile measures isolated shapes with OpenCV. For more complex frames it shows only visual terms that appear in both Moondream’s output and the lecture context. English captions use nearby transcript excerpts where available. Hindi speech retains the English summary. If vision fails, the worker keeps the lecture caption. It can mistranslate a term or infer details absent from the image. Click a caption to check the original video at that time.

### Environment

| Variable | Local default or requirement |
| --- | --- |
| TOKEN_KEY | Generated by setup. Encrypts pending Notion tokens. |
| NOTION_CLIENT_ID, NOTION_CLIENT_SECRET, NOTION_REDIRECT_URI | Required for sign-in. Never put the secret in the extension. |
| NOTION_PARENT_ID | Default page or database UUID. Settings can override it per browser. A database uses its first data source. Without either destination the gateway rejects submission. |
| LLM_API_KEY, LLM_MODEL | Free launcher supplies a local placeholder and `qwen2.5:3b`. Hosted mode needs a key. Default hosted model `gpt-4o-mini` must support JSON chat completions. |
| LLM_BASE_URL, ASR_MODEL | `https://api.openai.com/v1`, `whisper-1`. Missing captions use the audio transcription endpoint with timestamped verbose JSON. Usage may incur charges. |
| LLM_TIMEOUT | Model request timeout in seconds. 600 locally and 100 by default for hosted requests. |
| DATABASE_URL | `postgresql+psycopg://notes:local@db/notes` |
| BROKER_URL | `amqp://notes:local@broker:5672//` |
| REDIS_URL | `redis://redis:6379/0` |
| LLM_RPM, NOTION_RPM, YOUTUBE_RPM | Positive global request ceilings of 10, 150 and 60 per minute. Choose values below your quotas. Token and daily limits may still trigger retries. |
| MAX_ATTEMPTS, BACKOFF_SECONDS, MAX_BACKOFF | 5 attempts per stage. Delays of 2, 4, 8 and 16 seconds, capped at 30. Longer provider Retry-After delays take precedence. |

The [gateway](http://127.0.0.1:8000/docs) accepts jobs at `POST /jobs`. Status and outcomes are at `GET /jobs/{id}` and `GET /jobs/{id}/results`. The extension submits jobs and polls status for progress and links. The results endpoint is also available to API clients.

`POST /jobs/batch` accepts the same options and token as `POST /jobs`, with a `videos` array of 1–50 YouTube IDs instead of `youtube_url`. Duplicate IDs are collapsed in input order. The transaction stores the whole batch or none. Both submission routes return a private `control_key` with each job. Send it and an `action` of `pause`, `resume`, `prioritize`, `normal` or `cancel` to `POST /jobs/{id}/control`. Polling never returns the key. Set `recover` to true to enable automatic pausing after retry exhaustion for checkpointed work, as Chrome does.

## Operations

- Scale the free CPU profile with `docker compose -f compose.yaml -f compose.free.yaml up -d --scale worker=4`. Stop with `docker compose -f compose.yaml -f compose.free.yaml down`. For GPU runs add `-f compose.gpu.yaml` before the subcommand. Named volumes retain the queue and job state.
- Inspect `dead` in [RabbitMQ](http://127.0.0.1:15672) using the local account `notes` / `local`. Check Notion for the video title and source reference before resubmitting an uncertain write. Terminal jobs discard tokens and intermediate content.
- Start optional monitoring with `docker compose --profile metrics up -d prometheus grafana`. In [Grafana](http://127.0.0.1:3000) Explore, select Frameleaf and query `notes_jobs` or `notes_mean_seconds`. Change the initial local admin password on first use.
- See [testing and recovery](docs/verification.md) and [deployment](docs/deployment.md) for the isolated crash test, release ZIP and privacy considerations.
