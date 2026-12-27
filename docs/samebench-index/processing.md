# From extracted blocks to a searchable index

[Index](README.md) / Second pipeline

Suppose page 4 starts with a repeated course header, a paragraph about stale cache entries and a code sample. The query “old price after a write” should return a faithful passage and still point to page 4.

## 1. Normalize and clean

| Input | Action | Why |
| --- | --- | --- |
| Layout wraps and inconsistent line endings | Normalize prose, joining only obvious line wraps. Retain original spans | Match equivalent wording |
| Repeated footer on each page | Remove verified boilerplate from passage text and keep page metadata | Avoid matching the course title everywhere |
| Code, formulas and tables | Preserve indentation, symbols, headings, units and row associations | Protect the original meaning |
| Ambiguous OCR such as “₹1OO” | Recheck the image or record uncertainty | Avoid silently inventing a price |

For “The cached copy can remain stale.” followed by the footer “Page 4 of 30”, retain the sentence as evidence and preserve page 4 in `locations`. Do not strip every number or newline.

## 2. Split by meaning

Use headings, paragraphs, slide titles, code blocks and timestamped utterances to establish boundaries. Keep a definition and its example together when they fit. For mixed prose or transcripts, compare neighboring sentence windows using a pinned segmentation model. Strong local shifts in cosine distance suggest semantic breaks. Calibrate on labeled examples.

When there is no good cut, or segmentation inference fails, fall back to recursive splitting. Prefer paragraph, sentence, whitespace and finally safe token boundaries. Recount with metadata and provider prefixes. Never silently truncate text.

| Special case | Policy |
| --- | --- |
| Long table | Split row groups, repeat headings and preserve units |
| Code | Prefer function boundaries, then lines. Preserve the language and indentation |
| Cross-page paragraph | Preserve both source spans in order |
| Transcript | Group related utterances and keep all constituent time ranges |
| Figure | Associate the caption with its image. Label generated descriptions separately |

Start evaluation at 320 prose tokens, 480 formatted tokens maximum and zero overlap. Compare 32-token overlap for continuations. Treat these as experiments subject to model limits.

## 3. Separate evidence and search context

| Stored field | Example |
| --- | --- |
| `content` | A cached price can remain stale until expiry. |
| `search_text` | Cache-aside / Expiry — A cached price can remain stale until expiry. |
| `locations` | `[{"page":4,"block":"b5"}]` |
| `metadata` | Heading path, extraction method and quality flags |
| `ordinal` and `id` | Positive position and stable UUID fixed by the manifest |

Freeze the expected IDs, order, locations, profile and fingerprints before embedding. This lets a retry detect changed input or preprocessing.

## 4. Embed, index and evaluate

Use `multilingual-e5-base:768:search:v1` for retrieval. Desk pins the profile on `source_versions`. Index and Tutor share the pinned [multilingual E5 Base ONNX encoder](https://huggingface.co/intfloat/multilingual-e5-base/tree/d128750597153bb5987e10b1c3493a34e5a4502a/onnx) through the local `samebench-e5` package. Use the quantized CPU artifact and matching tokenizer, validated by SHA-256, with a 512-token truncation limit, attention-mask mean pooling, and L2 normalization. Index prefixes formatted documents with `passage: ` and Tutor prefixes questions with `query: `. The database stores `vector(768)` with cosine distance. Existing Gemini vectors require re-embedding before switching retrieval; the two profiles are incompatible. Semantic splitting can use a separate model.

- Index formats the frozen title and passage as `title: {title} | text: {search_text}`, using `none` for a missing title. Include the profile and formatted input in the fingerprint. A later display rename must not alter a retry.
- Tutor formats a query as `task: search result | query: {question}`. Use cosine distance for dense retrieval. Filter both search branches by scope and the exact profile.
- Submit independent content objects or separate requests for separate passages. A multipart input can yield a single combined vector. Reject cardinality mismatches. Send only authorized content to the configured provider.
- An incompatible model, width or template needs a new profile and re-embedding. Never truncate or pad a mismatched response locally. Compare English, Hindi, Marathi and Hinglish retrieval and live query latency before release.

Batch by item count, request size and token limits. With a sample 32-item cap, 65 passages can form groups of 32, 32 and 1. Require one independently mapped vector per passage. Reject missing IDs, duplicate IDs, wrong dimensions, non-finite values and zero vectors for cosine distance. Replay the batch if identity is ambiguous.

Commit each staged batch and its checkpoint together. PostgreSQL generates `search_vector` from `search_text` with the simple text configuration and indexes it with GIN. Start with scoped vector distance ordering. The baseline has no approximate vector index. Benchmark before adding one.

Evaluate exact terms such as TTL, paraphrases, source-specific questions and unsupported questions. Measure retrieval rank, citation accuracy and duplicate results. Verify that a query cannot cross workspaces or read a staging revision.

[Publication and recovery](publication.md) · [Tutor retrieval](../samebench-tutor/teaching.md)
