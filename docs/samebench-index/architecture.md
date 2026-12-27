# Index architecture

[Index](README.md) / Knowledge ingestion

One job processes one pinned source version. The first part of the pipeline turns different formats into ordered evidence blocks. The second part prepares searchable passages and publishes the complete set. Both run inside Index.

```mermaid
flowchart TD
    A["Desk commits job"] -->|"RabbitMQ"| B["Validate scope and claim"]
    B --> C{"Input"}
    C -->|"Upload or large paste"| D["Read pinned object"]
    C -->|"Inline paste"| N["Read revision text"]
    C -->|"URL"| E["Resolve and snapshot"]
    D --> F["Route and extract"]
    N --> F
    E --> F
    F --> G["Ordered evidence with locations"]
    G --> H["Normalize, clean and chunk"]
    H --> I["Enrich and embed"]
    I --> J["Stage vectors and terms"]
    J --> K{"Manifest complete and target current?"}
    K -->|"Yes"| L["Publish revision"]
    K -->|"No"| M["Keep existing publication"]
```

## Progress and durable boundaries

| Job stage | Expected evidence |
| --- | --- |
| `acquisition` | Verified, repeatable input and source identity |
| `extraction` | Ordered native or recognized blocks, locations, coverage and warnings |
| `normalization` | Shared structure with original positions |
| `cleaning` | Noise removed while preserving meaning |
| `chunking` | Ordered passages with stable IDs and source spans |
| `enrichment` | Search text, heading context and frozen manifest of expected passages |
| `embedding` | Validated vectors mapped to passage IDs |
| `indexing` | Staged rows with term index and committed checkpoints |
| `validation` | Exact manifest match, adequate coverage, correct profile and valid target |
| `publication` | Active pointer, readiness, job completion and outgoing event committed together |

The job stage explains the work. Job status distinguishes running, waiting and terminal states. Version status describes the source edition. [Desk](../samebench-desk/api/sources.md) shows all three through the [catalog](../database/views/source_catalog.md).

Bound downloads, parser processes, broker prefetch and provider concurrency separately. Keep heavy OCR off the event loop so the supervisor remains responsive. Renew leases during expensive work. Keep manifests and checkpoints scoped to the workspace and revision. Matching filenames never justify artifact reuse.

[Acquisition](acquisition.md) · [Processing](processing.md) · [Publication](publication.md)
