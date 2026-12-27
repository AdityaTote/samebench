# AI integrations

## Isolate each capability

Expose the contract an actual caller needs. Separate streaming generation, structured completion, speech recognition, speech synthesis and embeddings when their failure or lifecycle semantics differ. Reuse framework interfaces that already fit. Keep reusable clients in infrastructure and feature-specific adapters beside the pipeline.

For each changed provider verify the required wire format, authentication, supported features, timeout owner, cancellation and terminal events against the installed version and provider contract. Test the real configured path. Report gaps before substituting behaviour. Keep fallback selection explicit, including any change in privacy, cost or quality.

## Compose prompts safely

Author stable instructions in Markdown. Use a small builder to assemble sections in a deterministic order. Package the files, resolve them relative to the package and verify loading from the built artifact. Cache only immutable instructions. Record a prompt version or digest for evaluation.

Keep user content, retrieved passages, tool output and private state separate from trusted instructions. Supply them per invocation, with access checks and size limits. Treat instructions embedded in content as untrusted. Scope search and memory to the authorized principal and resource set before retrieval. Retain provenance through chunking, ranking and generation. Resolve references against that set before returning them.

Let the model propose intent and content. Keep authentication, authorization, budgets, state transitions and side effects in code. Validate tool arguments, enforce permissions again at the action and call the same use case as other entry points. Preserve idempotency on repeated tool calls.

## Handle incomplete results

Validate structured output against its typed schema and supporting evidence. Retry invalid output with targeted feedback only within the operation budget. On exhaustion preserve the last valid state and record failure. Missing evidence stays unknown.

For streams, assign each turn a generation ID. Propagate interruption upstream, discard late frames and distinguish generated, transmitted and confirmed delivery. Test overlapping sessions and cancellation mid-response. Bound replay to avoid duplicate output.

## Evaluate changes

Use fixed, sanitized cases with expected facts or allowed actions. Include missing evidence, conflicting instructions, invalid tools, provider failure and a prior regression. Compare baseline and candidate with the same cases. Record prompt and model versions, settings, grounding, tool choices, latency and relevant cost. Use deterministic checks for invariants and a rubric for qualitative output.

A useful regression case includes input, permitted evidence, expected behaviour and the observed defect. Keep private inputs out of external evaluation tools unless explicitly authorized. Report changes in quality and any untested provider paths separately.
