# One lesson, from PDF to the next call

[Engineering guide](README.md) / Worked example

A learner creates a workspace called *Caching*, uploads *Cache basics.pdf* and asks why a shop still shows ₹100 after a price change to ₹120. Page 4 describes a cache entry with a time to live (TTL). The source and page are illustrative. Short labels stand for UUIDs.

## 1. Get one searchable source

```mermaid
sequenceDiagram
    participant B as Browser
    participant D as Desk
    participant S as Private S3
    participant Q as RabbitMQ
    participant I as Index
    B->>D: Reserve PDF in workspace W
    D-->>B: Source S, revision 1, scoped PUT
    B->>S: Upload exact bytes
    B->>D: Complete S revision 1
    D->>S: Verify size, identity and object version
    D->>D: Commit revision, job and outbox
    D-->>B: 202 Accepted
    D-->>Q: Via outbox relay
    Q->>I: Job for revision 1
    I->>S: Read pinned object
    I->>I: Extract, index, validate and publish
    I-->>Q: ACK durable outcome
    B->>D: Read catalog
    D-->>B: Active 1, target 1, searchable
```

The PUT confirms storage. Completion schedules work. Join becomes available when any source is searchable. A replacement can be in progress while revision 1 remains active. [Desk](samebench-desk/api/sources.md) shows both statuses.

## 2. Hear a grounded answer

```mermaid
sequenceDiagram
    participant B as Browser
    participant D as Desk
    participant T as Tutor
    participant P as PostgreSQL
    participant R as Recall
    B->>D: Join W
    D->>P: Record request, session C, slot and grant
    D-->>B: 201, grant and budget
    B->>T: SDP offer and grant
    T->>P: Consume grant, claim peer and load context
    T-->>B: SDP answer
    B->>T: WebRTC connected
    T->>P: Mark C active
    B->>T: Why is the old price visible?
    T->>P: Search authorized published chunks
    P-->>T: S, revision 1, page 4
    T-->>B: Explain stale copy
    B->>T: Confirm playback and hang up
    T->>P: Seal turns, settle time, meter usage and enqueue completion
    T-->>B: Confirm closure
    T-->>R: Via outbox and RabbitMQ
    R->>P: Schedule three independent tasks
    B->>D: Read available results
```

Tutor might say, “The shop saved ₹100 in its cache. The database now says ₹120, but the shop may still read the cached copy until it expires or gets refreshed.” It keeps the source with the turn. If the learner asks “Where does it say that?”, Tutor rechecks access and answers “Page four of Cache basics.”

## 3. Check the clock

| Moment | Connected seconds | Trial seconds left |
| --- | ---: | ---: |
| Admission | 0 | 1,200 |
| Network drops | 45 | 1,155 |
| Reconnect after 12 seconds offline | 45 | 1,155 |
| Another 45 seconds connected | 90 | 1,110 |
| Duplicate hangup | 90 | 1,110 |

Setup and reconnect grace consume no connected seconds. The final balance stays with the account across workspaces.

## 4. Return tomorrow

Recall can finish the study report while analysis retries. Desk shows each outcome independently. If the learner predicted ₹100 and asked whether a delayed reader could restore an old price, Recall may record the prediction as demonstrated understanding and the concurrency question as open. A new session can begin with that question.

If the learner interrupted before hearing the expiry explanation, exclude that tail from the transcript and every derived result. See [playback](samebench-tutor/pipeline.md) and [learning evidence](samebench-recall/memory.md).
