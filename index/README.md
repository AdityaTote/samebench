# Samebench Index

Index consumes Desk's `source.ingestion.v1` messages and publishes complete revisions to the shared PostgreSQL search views. Desk's outbox relay also delivers Index's scheduled retries and ready notifications. Apply the repository's shared migrations and run the relay before starting Index.

## Run locally

1. Start the dependencies in `../compose.yaml`. Provision a private S3 bucket and use the same bucket in Desk and Index. For local S3, provide `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `INDEX_S3_ENDPOINT`. In deployed environments, use the service's AWS role and private bucket.
2. Set the values in `.env.example` through the environment or a local `.env`. Set an approved Gemini key and two distinct operation tokens. Each token setting is a JSON array to support rotation.
3. Edit `config/config.toml` for application limits, model paths and the shared embedding model/profile. Existing `INDEX_*` environment settings override the file. The embedding model, profile and dimensions are validated against the shared Tutor/PostgreSQL contract.
4. Run from `index/`:

   ```sh
   uv sync --locked
   uv run --no-sync uvicorn src.main:app --host 127.0.0.1 --port 8081 --no-access-log
   ```

Deploy one Uvicorn process per instance behind private TLS. Authenticate `/health` and `/ready` with a probe token, and `/metrics` with a metrics token. Index supports inline and object-backed UTF‑8 pastes, and stored TXT and Markdown. The storage checksum is verified even when S3 has no version ID.

### Optional extractors on Linux

- For DOCX, PPTX, images and static HTML, run `uv sync --locked --extra documents` and set `INDEX_DOCUMENT_PARSERS=true`. Install Bubblewrap with user namespaces available and Tesseract with English, Hindi and Marathi language packs. Set `INDEX_TESSDATA` for a separately provisioned tessdata directory.
- For PDF, run `uv sync --locked --extra documents --extra pdf`. Provision Docling's layout and TableFormer model files, for example with `uv run --no-sync docling-tools models download layout tableformer --output-dir /path/to/models`. Set `INDEX_PDF_MODELS` to that directory. Include `osd.traineddata` and `configs/tsv` in custom tessdata. Model downloads are a provisioning step; extraction runs offline. PDF jobs are limited to 32 pages and may fail when the worker cannot verify substantive coverage. Size, runtime and process memory limits apply independently.
- Turn on `INDEX_ALLOW_REMOTE` only where network egress restricts source fetches to public destinations. The fetcher validates every redirect and resolves the destination before connecting; it freezes the response in private S3 for retries. A URL can resolve to a supported file as well as HTML.
- For publicly reachable legacy DOC/PPT, install LibreOffice and the `documents` extra, then set `INDEX_LEGACY_OFFICE=true`. The sandbox recognizes the Office container and converts it into OOXML using a disposable LibreOffice profile with scripts and document updates disabled. Direct uploads require a matching Desk MIME mapping.
- For JavaScript rendering, install `--extra browser`, provision Playwright Chromium and set `INDEX_BROWSER_EXECUTABLE` to its executable. Enable remote acquisition and the document parsers. Chromium has no direct network access: a bounded bridge provides anonymous same-origin GETs through the validated fetcher. The captured HTML becomes the private snapshot for retries. Cross-origin resources, authenticated pages, and WebSockets are unsupported.
- For uploaded audio/video, install `--extra documents --extra media`, provision FFmpeg, Tesseract, and a local CTranslate2 Whisper model with its tokenizer, then set `INDEX_SPEECH_MODEL` to that directory. Audio is decoded and transcribed offline with timestamped evidence. Video also includes OCR from deduplicated samples taken every 15 seconds. Media processing is capped at ten minutes per source. Provision a deployment memory limit for the sandboxed browser and media workers before enabling them.
- Approved WebVTT and SRT resources can be imported by URL as timestamped evidence. YouTube links still require an account-scoped, authorized caption source; Index does not download from YouTube with service-wide credentials.

Search uses the documented `gemini-embedding-2:768:search:v1` profile. For optional local semantic splitting, install `--extra semantic` and point `INDEX_SEMANTIC_MODEL` at the `model.onnx` and `tokenizer.json` files from the [`onnx` directory of the pinned multilingual E5 small revision](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx). Index checks the model files before use and falls back to bounded recursive splitting if the model or a reliable boundary is unavailable. This is a candidate pending corpus evaluation.

The Gemini embedding response does not expose billed token usage through the current adapter. The worker records observed storage and OCR measurements.

## Verify

```sh
uv sync --locked --extra documents --extra pdf --extra semantic --extra browser --extra media
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync pyright
uv run --no-sync pytest
```

To enable the Desk integration test, set `INDEX_TEST_DESK_URL` to a **disposable** Desk instance and point Index's database, RabbitMQ and S3 settings at its isolated dependencies. The test writes synthetic accounts and sources through Desk and substitutes deterministic Gemini vectors. To run sandbox extractor checks, set `INDEX_TEST_TESSDATA` and optionally `INDEX_TEST_PDF_MODELS` or `INDEX_TEST_BROWSER` to the provisioned test assets. The extractor tests use generated documents and images.

When the cause of a permanent failure has been resolved, an authorized operator can run `uv run --no-sync python -m src.worker.replay <job-id>`. The command queues another attempt for a failed, still-authorized target revision. For changed source bytes, create a replacement through Desk.
