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
