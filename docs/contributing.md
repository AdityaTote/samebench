# Maintaining the engineering guide

[Engineering guide](README.md) / Contributor reference

| Change | Update together |
| --- | --- |
| Service ownership | [System architecture](architecture.md), [integration contracts](contracts.md) and both service guides |
| Route, event or status | Producer contract, consumer behavior, failure case and one example |
| Column, view or trigger | [Master SQL](database/schema.sql), [table map](database/01-table-map.md), field dictionary, service access maps and migration plan |
| Approved design change | [Decision record](decisions.md), examples and acceptance checks |

Use the canonical names and relative links. Keep one SQL baseline. Each service explains its access and transaction boundaries without maintaining a separate schema. Leave class layouts and framework wiring outside the HLD.

Start with the learner-visible outcome. Name the sender, recipient, protocol and durable effect for each handoff. Mark proposals and illustrative settings. Keep one authoritative definition per contract and link to it wherever it is consumed.

Before merging, follow links from the root guide, render diagrams in the repository viewer, parse JSON examples and compare APIs with the route directory. Check database changes against the field dictionaries. Exercise one success, one duplicate, one access denial and one dependency failure.

## Writing references

- [Diátaxis](https://diataxis.fr/) guided the separation of design explanations, worked examples, troubleshooting and reference pages.
- [C4 model diagram types](https://c4model.com/diagrams) informed the system, service and interaction views.
- [Google Technical Writing, Documents](https://developers.google.com/tech-writing/one/documents) informed scope statements and task-oriented navigation.
- [Azure Architecture Center, Web API design](https://learn.microsoft.com/en-us/azure/architecture/best-practices/api-design) informed the resource and response reference.

These resources guide presentation. The architecture and interfaces come from Samebench’s design decisions.
