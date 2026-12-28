# Run the Docker backend with Next.js on the host

`docker-compose.yml` runs **Desk, Index, Tutor and Recall** using four multi-stage Dockerfiles (`docker/desk.dockerfile`, `docker/index.dockerfile`, `docker/tutor.dockerfile`, and `docker/recall.dockerfile`). The Python runtime images contain the locked runtime dependencies and service source; the Go runtime contains a stripped static Desk binary on Alpine with CA certificates copied from the build stage. The existing PostgreSQL/pgvector, RabbitMQ and Versity S3 definitions are reused from `compose.yaml`. One-shot jobs apply the migrations and prepare the private bucket and browser upload CORS.

This setup targets Linux Docker Engine and recent Compose (2.30 or newer). Desk uses host networking so it signs the same loopback S3 URL that the host browser uploads to. Tutor uses it so the host browser can reach WebRTC's dynamic UDP sockets. Index and Recall stay on the Compose network. Docker Desktop users need host networking support enabled and should verify browser media connectivity; production TLS and TURN are deployment configuration.

## Configure once

From the repository root run `bash docker/init-env.sh` to create four ignored env files under `env/` with mode 600. The script generates independent probe and metrics tokens per worker, Desk's access and avatar secrets, and a matched Desk/Tutor signing pair. It refuses to overwrite existing files. Keep these values across restarts. The `.example` files document the keys.

Add these provider credentials directly to the private files using unquoted values:

| File | Set these values |
| --- | --- |
| `env/.env.index` | Local model paths and worker tokens |
| `env/.env.tutor` | `SARVAM_API_KEY` for speech and conversation |
| `env/.env.recall` | `LLM_API_KEY` for reports and teaching memory (a Sarvam key with the default configuration) |
| `env/.env.desk` | Optional `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` for Google sign-in and linking |

The same authorized Sarvam key can serve Tutor and Recall. For Google, register `http://localhost:3000/auth/google/callback` and `http://localhost:3000/settings/google/callback` with Google. Adjust both URLs if you override `WEB_ORIGIN`.

Tutor needs the [Indic Smart Turn model](../tutor/README.md#local-setup) at `tutor/models/indic-smart-turn-base-int8.onnx`. Compose mounts it read-only. The Index image includes all locked extraction extras, Bubblewrap, Tesseract, LibreOffice, FFmpeg and Chromium runtime libraries. Provision the following assets under the ignored `index/models/` directory before starting Compose. The paths in `env/.env.index.example` match the read-only container mount.

| Directory | Required contents |
| --- | --- |
| `pdf/` | Docling layout and TableFormer assets from the documented model provisioning command |
| `ocr/` | Tesseract English, Hindi, Marathi and orientation data, plus `configs/tsv` |
| `whisper/` | Local CTranslate2 Whisper model and tokenizer |
| `e5/` | Pinned multilingual E5 Small ONNX model and tokenizer for semantic splitting |
| `e5-base/` | Required quantized E5 Base ONNX model and tokenizer for Index and Tutor |
| `browser/` | Playwright-compatible Chromium headless shell and its accompanying resources |

Follow the [Index setup](../index/README.md) to provision these assets. Use the pinned Playwright version in `index/uv.lock` to install Chromium, then copy the entire headless-shell executable directory into `index/models/browser/`. Keep the assets readable by the container's non-root UID. Local Index uses one concurrent job and a 4 GiB memory limit to bound PDF and media extraction. Docker's default seccomp policy blocks nested namespaces, so the Index-specific profile derives from [Moby's default profile at 8c7b0d2](https://github.com/moby/profiles/blob/8c7b0d245fcc96dcb12ded02e1c2a976933cda90/seccomp/default.json) and permits the namespace and mount calls needed by Bubblewrap. The Index container drops all capabilities and disallows privilege escalation. Docker system-path masking is disabled for this worker so Bubblewrap can mount a fresh private `/proc` in its nested PID namespace. Kernel capability checks and the existing network-isolated parser sandbox remain active. YouTube captions retain their separate authorization and deployment gate.

## Start and stop

```sh
docker compose -f docker-compose.yml up -d --build --wait --wait-timeout 120
```

`docker-compose.yml` defaults to the separate `samebench-backend` project and ports 55432 (PostgreSQL), 55672/55673 (RabbitMQ), and 59000 (S3). Each backend service reads all of its settings and secrets directly from its `env/.env.<service>` file (no `environment:` overrides in Compose for `desk`, `index`, `tutor`, or `recall`). If you change a host port in Compose, update the matching URL/port in `env/.env.desk` and `env/.env.tutor`. Use new volumes; a database created by manually running SQL has no migration ledger and is not adopted automatically. Test env files can be selected with `SAMEBENCH_ENV_DIR` (an absolute path). Use URL-safe database and broker credentials when overriding local defaults.

Run Next.js separately:

```sh
cd web
bun install --frozen-lockfile
NEXT_PUBLIC_DESK_ORIGIN=http://localhost:8080 \
NEXT_PUBLIC_TUTOR_ORIGIN=http://localhost:8092 \
  bun run dev
```

Open [http://localhost:3000](http://localhost:3000). Add `NEXT_PUBLIC_GOOGLE_SIGN_IN=true` only when Google is configured. Use `localhost` consistently so browser cookies and CORS match. Health checks verify startup and local dependencies; live provider requests and browser media require a separate test.

```sh
docker compose -f docker-compose.yml ps
docker compose -f docker-compose.yml logs desk index tutor recall
docker compose -f docker-compose.yml stop
```

`stop` retains the database and bucket.

### Rebuild Index and replay a failed job

From the repository root, with the local backend dependencies running:

```sh
docker compose -f docker-compose.yml up -d --build --no-deps --wait --wait-timeout 180 index
docker compose -f docker-compose.yml exec -T index python -m src.worker.replay "$JOB_ID"
```

Set `JOB_ID` to the failed job UUID before running replay. The replay command only queues the next attempt. Desk's outbox relay must be running to dispatch it. For PDFs, follow the [coverage and publication checks](samebench-index/publication.md#recovery-rules) before counting the replay as successful.

### Migrate an existing local Gemini index to E5 Base

For the local development database before any transcript turns exist, stop Desk,
Index and Tutor, then run the offline migration against the saved manifests.
The migration is transactional, updates frozen passage fingerprints and chunk IDs,
and retains the old immutable artifacts. It rejects running ingestion jobs and
databases containing transcript turns because existing citation IDs would need
a separate migration. New installations have no old revisions to convert.

```sh
docker compose -f docker-compose.yml build desk index tutor
docker compose -f docker-compose.yml stop desk index tutor
docker compose -f docker-compose.yml run --rm --no-deps index python -m src.worker.indexing.migrate_embeddings
docker compose -f docker-compose.yml up -d --wait --wait-timeout 180 desk index tutor
```

Only start the new services after the migration succeeds. Keep the existing
PostgreSQL, RabbitMQ and private object storage running throughout.
