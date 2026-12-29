# Acquisition and source routing

[Index](README.md) / First pipeline

## Load the exact input

An upload has a verified private object key and, when available, an object version. For `paste` read `source_versions.inline_text` when present. Otherwise fetch the pinned UTF-8 object. Require exactly one path and use the same text processing stages for both. Preserve line breaks and origin metadata. A URL starts with the original address. Capture a repeatable snapshot for retries. A changed resource should create a new revision.

Desk validates initial metadata and limits. Index resolves the authorized revision from the job before reading bytes. For remote input, restrict schemes, destinations and redirects at every hop. Bound bytes, decompression and elapsed time. Reject login or consent pages in place of expected content. Inspect the actual format using a bounded decoder. A PDF served without a filename extension still routes to document processing.

## Select a processor

| Detected input | Processing path | Locations and quality checks |
| --- | --- | --- |
| PDF | Docling layout and native spans first. Apply OCR to scanned or broken regions. Use an enabled vision model for difficult handwriting and diagrams | Physical page, printed label, heading, table and region. Preserve coordinate units |
| DOCX or PPTX | Parse document styles, paragraphs, tables, slide elements and notes. Convert legacy DOC or PPT in isolation with macros disabled | Verified paragraph or slide identity. Only supply page numbers for stable rendering |
| Website or blog | Async HTTPX and Trafilatura, BeautifulSoup fallback. Use permitted browser rendering when scripts are necessary | Resolved address, snapshot, headings and code. Exclude navigation and banners |
| YouTube or captions | Resolve video identity and authorized existing captions using a dedicated provider. Accept user-provided transcript text as fallback | Video ID, canonical URL, language, start, end, caption type and provider |
| Image or screenshot | OCR visible text. Label any generated interpretation separately | Original image region and confidence limitations |
| Audio | Transcribe bounded segments and reconcile overlaps | Time range, language and reliable speaker information |
| Uploaded video | Align timed speech with selected slide or frame evidence | Timestamp ranges. Remove repeated static frames |
| Text or Markdown | Preserve original UTF-8 content, headings, code fences, lists and paragraphs | Section and line spans. Preserve meaningful indentation |

A selectable footer can conceal an otherwise scanned page. Inspect page regions before deciding that native extraction is complete. Prefer reliable original text when OCR duplicates the same coordinates. Keep table units and header relationships. For unreadable formulas preserve the original region and flag the limitation.

### PowerPoint coverage

The Office sandbox uses Tesseract on up to 12 uncropped picture shapes per deck. It keeps recognized text with the original slide number and picture ID. The existing parser time and memory limits still apply. OCR does not infer diagram relationships. Cropped or unreadable pictures, uncertain OCR, additional pictures beyond the limit, and unsupported drawings such as connectors flag incomplete coverage. Index rejects partial results so the previous searchable revision remains available. For a text-only alternative, replace the visuals with a description in the slide body or notes.

### PDF extraction

A sandboxed page count rejects PDFs outside 1–1,000 physical pages. Index then runs sequential, inclusive ranges of at most 32 pages in separate parser processes. These ranges use the original 1-based page numbers; block IDs are scoped to their batch, and citation pages and coordinates stay relative to the original PDF.

Index accepts a batch only when conversion succeeds and every requested page has evidence or is verified blank. If layout-based OCR returns no evidence for a nonblank page, the same sandbox tries full-page Tesseract OCR and retains only high-confidence text with page coordinates. A page still missing evidence blocks the batch.

Index uploads and verifies the batch in private S3 before recording its checkpoint in PostgreSQL. Only after all ranges pass does Index assemble the extraction and freeze a manifest for embedding. The default input limit is 50 MiB. Each batch has a four-minute conversion budget and a five-minute outer sandbox deadline; memory and output limits still apply. A PDF may have up to 32,768 extracted blocks and 32,768 passages, with a 128 MiB manifest limit.

## Extraction handoff

This abbreviated example uses short labels for IDs. The worker resolves actual UUIDs from the job.

```json
{
  "schema": "extraction.v1",
  "workspace_id": "W1", "source_id": "S1", "version": 1,
  "source_type": "pdf", "title": "Cache basics",
  "coverage": "partial",
  "warnings": [{"code": "LOW_OCR_QUALITY", "page": 5}],
  "blocks": [
    {"id":"b4","kind":"heading","level":1,"method":"native","text":"Expiry","location":{"page":4}},
    {"id":"b5","kind":"paragraph","method":"native","text":"A cached price can remain stale until expiry.","location":{"page":4}}
  ]
}
```

Preserve reading order, parent headings, method versions, skipped spans and reasons in the full manifest. Reject duplicate IDs, dangling references, invalid time ranges and mismatched identities. Unknown timing is different from zero. Keep large artifacts private and forward references to [the next pipeline](processing.md).

## YouTube caption snapshots

YouTube link acquisition has its own disabled-by-default `INDEX_ALLOW_YOUTUBE` setting. When enabled, the learner-submitted URL supplies the video ID to the caption provider. Generic URL acquisition continues to reject YouTube hosts. The candidate `youtube-transcript-api` adapter accesses only existing captions in permitted scenarios and must remain disabled until authorization and deployment reliability are verified. No automatic media acquisition or transcription is part of this route.

Pin the validated extraction snapshot before chunking. Each caption block has `method: "caption"` and a location with `video_id`, `url` (canonical watch URL), `language`, `caption_type` (manual or auto-generated), `provider`, `start_seconds` and `end_seconds`. The frozen manifest retains those locations and published chunk locations also carry `start_ms` and `end_ms`. Retrying a frozen snapshot does not call the provider again. Permanently unavailable, unsupported or restricted captions require an authorized transcript upload or paste; transient provider errors follow the existing bounded retry budget.
