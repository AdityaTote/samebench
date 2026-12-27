# Frontend verification

## Establish checks

Turn each requirement into user input, observable UI result, backend effect and the highest-risk failure that must not produce a misleading success. For bugs, reproduce with the smallest data set and state. Test changed behavior rather than implementation details. Check the actual dependency manifests and use the configured package manager and scripts; do not invent test or build names.

| Boundary | Verify |
| --- | --- |
| Components | Rendering, inputs, disabled/pending behavior, accessible names and relevant keyboard events. |
| Data/API | Contract decoding, authorization, error mapping, cache reconciliation and changed/duplicate intent. |
| Async lifecycle | Navigation, cancellation, stale responses, retries, cleanup and loss of connection. |
| User flow | The actual route and action through data loading, mutation and observable result. Test recoverable failure and resumption. |
| UI | Narrow/wide viewport, real content length, keyboard focus, empty/error/loading states and no unintended clipping or overflow. |

## Run relevant tooling

From the correct application root, run the configured formatter or lint, type checking, affected test suite and production build, where supported. Inspect errors, fix the earliest violated contract, and rerun targeted and broader affected checks. Do not disable lint/type checking, relax tests or bypass authorization to get a green result. Keep e2e/test fixtures separate from production code.

For browser checks, run the existing local development/test workflow with isolated test credentials and dependencies. Exercise the visible interaction instead of only inspecting static markup. Verify that state changes and the backend result agree. Check the browser console for actionable errors and the network contract for failures without exposing tokens, sensitive requests or private data. Confirm keyboard and focus behavior, form validation and responsive layout. For media, use suitable controlled fixtures or actual permitted devices; do not claim live media success from a fake event.

Use real local integration when available; a mock proves a known simulated response, not an external provider or backend workflow. Mark external access, browser/device tests and missing scripts that block validation. End with the outcome, checks actually run and their results, material changes and remaining verification gaps.
