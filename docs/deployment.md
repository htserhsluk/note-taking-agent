# Distributing Frameleaf

The extension is plain Manifest V3 JavaScript. The backend remains a separate deployment. The default package points to the user's own machine.

```sh
python tools/package.py
python tools/package.py --gateway https://notes.example.org
```

Each invocation writes dist/frameleaf.zip with manifest.json at the root. The hosted build scopes its gateway permission to the chosen hostname. Inspect the archive and load its extracted folder in a clean profile for testing.

## Before public distribution

- Deploy the Compose services on a private network. Replace local database and broker passwords and update their URLs together. Persist PostgreSQL and RabbitMQ storage. Keep the database, Redis, monitoring and management ports private.
- The supplied gateway targets a trusted single-user installation. **Do not expose it directly to the Internet.** For shared use add authenticated sessions, ownership checks on job reads, per-user quotas, retention policies and an HTTPS reverse proxy. Restrict access to metrics and documentation. A key embedded in a browser extension cannot protect paid model usage.
- Register the release extension's own chromiumapp.org redirect with Notion. It can differ from the unpacked ID. Set the backend redirect accordingly and verify OAuth in the release build. Use separate local and release configurations.
- Prepare original store icons, screenshots, a privacy policy, support contact and permission disclosures. Submit the hosted ZIP through the Chrome Web Store developer dashboard when ready. This project does not publish automatically.

## Data flow

The content script reads a video ID on click. Chrome local storage holds the Notion authorization and job history. Disconnect removes local authorization. Clear finished removes completed items from this browser. Revoke integration access in Notion to withdraw the remote grant.

The backend receives a video URL, token and destination. Pending tokens are encrypted in PostgreSQL. Broker messages contain identifiers and, for dead letters, error codes. YouTube receives media requests. The model provider receives transcript chunks or audio when captions are unavailable. Notion receives the final text and images. Temporary files are scoped to each worker task. The database retains job metadata, status, warnings and page URLs after completion. Protect backups and restrict access to the host.

The library uses the existing Chrome storage and gateway permissions. The gateway receives a playlist ID when previewing a public playlist. Export requests send the selected job IDs and current Notion authorization to the gateway, which reads the corresponding pages and returns Markdown or a ZIP without storing the export on disk. The database keeps a keyed digest for matching submissions after deleting the encrypted token. Protect local downloads and print output as copies of your notes.

## Local study storage

The free profile sets `STUDY_DB` on the gateway. Its separate `study-db` container has no published port. The `study_data` volume retains indexed plaintext excerpts, cue times, job identifiers, a browser key digest and 384-dimensional embeddings. The gateway uses local Ollama for both embeddings and answers. Running the base Compose file alone leaves study routes disabled.

Indexing requires an explicit click. Reads use the random Chrome profile key and recheck access to all selected Notion pages. The key and hashed review schedule live in trusted Chrome storage. Clearing history or disconnecting does not erase the index. Refresh selected pages to replace stale content. Use **Clear study data** before uninstalling because losing the profile key leaves orphaned records. Protect Docker volumes and backups. This single-user gateway is intended for localhost only.


The optional transcript setting re-fetches a lecture and stores timed excerpts beside notes. Expired transcript rows and their vectors are removed on database access, at gateway startup and hourly while it runs. Expiry does not delete notes, review schedules, backups or text already displayed in an open tab. Reindexing with a retention period restarts the clock. Prior questions stay in page memory and up to four accompany each follow-up to the local gateway. Changing selections or disconnecting clears the thread.

## Local models

The launcher pulls Moondream (about 1.7 GB) for screenshot descriptions. Vision uses four CPU threads and unloads after one idle minute to leave GPU memory available. The launcher preloads Qwen and all-minilm. Use `python tools/start.py --no-prewarm` to defer loading. Add `FRAMELEAF_VISION=0` to `.env` to skip the vision model. Set `OLLAMA_MAX_LOADED_MODELS` (default 2), `OLLAMA_KEEP_ALIVE` (10m) and `OLLAMA_GPU_OVERHEAD` (536870912 bytes reserved) to tune memory use. Restart with the launcher after edits. On low-memory GPUs try one loaded model, or use `--cpu`. Switching models can slow concurrent jobs.


## Queue operations

Version 1.4 adds migration 003. Upgrade the gateway, relay and workers together after draining active jobs. The relay keeps waiting stages in PostgreSQL and defaults to two in-flight stages. Set `QUEUE_SLOTS` on the relay to the number of available worker processes when changing the deployment size. Run a single relay for this dispatch limit.

Chrome stores the per-job control key in trusted local storage. Treat it as a credential. The server checks it using the existing token encryption key. A pause or cancellation increments the delivery generation, so a worker with an older generation cannot overwrite that decision. Publishing is locked because Notion may have accepted a request before a response arrives. Paused work, including interrupted jobs, keeps plaintext checkpoints in PostgreSQL and an encrypted token. Disconnecting Chrome does not cancel jobs.

## Upgrade to 1.5

Finish or cancel active jobs before upgrading. Keep the existing volumes, encryption key and OAuth configuration. Back up PostgreSQL before applying migration 004. Run `python tools/start.py --rebuild` and reload Frameleaf under `chrome://extensions`. Refresh open YouTube tabs. Check `/healthz` and open the Library. Previous jobs have no recorded worker time and remain outside speed calculations.

Use the free overlay only for a trusted personal machine. It enables aggregate monitoring on the gateway and adaptive dispatch on the relay. Leave `FRAMELEAF_INSIGHTS` unset for shared services. [Read the monitoring and privacy guide](release-1.5.md) before distributing a build.
