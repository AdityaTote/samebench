---
name: backend-engineering
description: Design, implement, debug, test or review Go and Python backends. Use for APIs, SQL, queues, workers, AI pipelines and local development infrastructure.
---

# Backend engineering

## 1. Establish the contract

Read applicable project instructions, the closest working feature, and the relevant contract or failing test. Inspect the current diff and preserve unrelated edits. For a new project, use the defaults in the relevant references.

Trace one real input to its observable outcome. Identify the caller, trusted identity, data owner, durable writes and external effects. For a bug, capture the smallest reproduction and the first place actual behaviour diverges. Before editing, identify what must succeed, what must fail, and what must stay unchanged.

## 2. Choose the necessary references

Read each matching row before changing or reviewing that part of the system. Resolve links from this skill directory.

| When the task touches | Read |
|---|---|
| Go modules, interfaces, sqlc or goroutines | [Go](references/go.md) |
| Python models, FastAPI, async clients or workers | [Python](references/python.md) |
| HTTP, identity, untrusted input, secrets, storage or logs | [Boundaries and diagnostics](references/boundaries.md) |
| SQL writes, migrations, concurrent updates, events, retries or shutdown | [Data and delivery](references/delivery.md) |
| Providers, prompts, tool calls, retrieval, streaming or model quality | [AI integrations](references/ai.md) |
| Implementation, bug reproduction, test failures, Compose or release checks | [Verification](references/verification.md) |

## 3. Decide what can proceed

- For reviews, report reproducible defects by severity with locations, impact, a corrective action and missing coverage. For design requests, explain the trade-off and recommend a choice. Keep both read-only unless asked to edit.
- For implementation, proceed with scoped files, extractions, compatible dependencies, settings and tests. Explain API changes and their effect on callers. Prefer a small local function for simple logic and a maintained dependency for complex algorithms or protocols.
- Raise material concerns before implementing. Give the consequence, evidence and smallest alternative. Get a decision for an unapproved schema change, breaking contract, changed business rule, architectural replacement, provider switch or new provider fallback. Respect decisions already made. Continue independent work.
- If an integration lacks a required capability, show the gap. Preserve the chosen provider and explicit failure until the developer selects an alternative.

## 4. Implement the complete path

Keep the use case readable from its entry point. Name each operation by its outcome. Extract a coherent responsibility or a repeated rule that must change together. Keep local helpers beside their owner and promote them only when independent callers share the same meaning. Comment surprising constraints and trade-offs.

Pass typed inputs and dependencies explicitly. Validate at trust boundaries. Let internal functions rely on their contracts and enforce business invariants where state changes. Use a narrow adapter at a replaceable boundary. Add a layer or file only when it owns behaviour, state or a contract.

For Python, keep imports at module scope and follow the [handler, service and repository layout](references/python.md#place-code-by-ownership) for workers.

Keep one execution path across local and production environments. Ship the actual integrations, cancellation, error paths and resource cleanup required by the task. Update affected documentation, contracts and example settings with the code.

## 5. Prove the outcome

Verify the success case, the highest-risk failure and each preserved invariant from step 1. Resolve failing tests against the agreed behaviour. Never weaken a check or add a production bypass to get a passing result.

Review the final diff for scope, leaked data and generated drift. Report the outcome, material decisions, new dependencies or settings, checks actually run and their results. Name each unverified path and its blocker. Distinguish a passing component check from a verified full workflow.
