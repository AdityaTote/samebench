# Samebench · Engineering guide

Samebench teaches from a learner’s own material. A **workspace** keeps sources and learning progress across lessons. A **session** is one call, including any short reconnects. Tomorrow the learner can start a new session in the same workspace and continue from an open question.

This guide describes the V1 backend design in one monorepo. It covers responsibilities, high-level flows, data boundaries and interface contracts. Examples describe expected behavior. See [open decisions](decisions.md) for assumptions that need implementation or integration tests.

## Start here

1. Read the [system architecture](architecture.md) to see which service owns each decision.
2. Follow [a lesson from PDF to the next call](lesson.md) to see which records change along the way.
3. Use the [integration contracts](contracts.md) to trace an HTTP request, job or event across services.

## Service directory

| Service | Question it answers | Design | Interface | Data |
| --- | --- | --- | --- | --- |
| [Desk](samebench-desk/README.md) | Who can study here and what can they access? | [HTTP application](samebench-desk/architecture.md) | [38 HTTP routes](samebench-desk/api/README.md) | [Desk tables](samebench-desk/database.md) |
| [Tutor](samebench-tutor/README.md) | What should the learner hear next? | [Live calls](samebench-tutor/architecture.md) | [Signaling and control](samebench-tutor/api.md) | [Tutor tables](samebench-tutor/database.md) |
| [Index](samebench-index/README.md) | Which passages are ready to teach from? | [Ingestion](samebench-index/architecture.md) | [Jobs and probes](samebench-index/api.md) | [Index tables](samebench-index/database.md) |
| [Recall](samebench-recall/README.md) | What happened, and what should carry forward? | [Post-call processing](samebench-recall/architecture.md) | [Events and probes](samebench-recall/api.md) | [Recall tables](samebench-recall/database.md) |

## Shared references

- [Database and relationships](database/README.md) · [Master PostgreSQL schema](database/schema.sql) · [All table dictionaries](database/01-table-map.md)
- [Worker HTTP endpoints](worker-operations.md) · [Failure and recovery](database/04-worker-reliability.md) · [Verification and troubleshooting](database/05-verification.md)
- [Maintaining this guide](contributing.md)

Use a Markdown viewer with Mermaid support to render diagrams. Tables and text cover the same flows. Internal links work from the extracted `docs/` directory.
