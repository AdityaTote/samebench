# Frontend architecture and data

## Routing and components

- Follow the existing router and directory conventions. In a Next.js App Router application, keep server-only work in Server Components and server modules where possible; introduce client boundaries for browser APIs, event handlers, effects and interactive state. In a Pages Router application, follow its established data-fetching and rendering patterns. Do not migrate routers as an incidental change.
- Keep route entry points focused on composition; put feature-specific components, hooks and types next to their owner. Extract reusable behavior only when its contract is coherent. Keep data fetching and authorization logic separate from presentation. Do not expose server-only modules or credentials in a browser bundle.
- Use strict, expressive TypeScript types. Narrow external data with runtime checks at trust boundaries instead of asserting untrusted values. Prefer discriminated unions for distinct async states. Avoid `any`, non-null assertions and unsafe casts used only to silence the compiler; resolve the actual type mismatch.

## State and async operations

Distinguish server/cache data, URL state, local interaction state and forms. Use the project's state and query tools. Derive display values rather than copying them into state. Do not replace stable server/cache data with a second independent store for convenience. Preserve the existing invalidation strategy; after a write reconcile the actual returned result with all affected views.

- Give async work a meaningful identity. Ignore or cancel results that no longer belong to the active resource/request. Abort network work on navigation where supported; stop polling, subscriptions, timers and media on cleanup.
- Represent idle/loading/success/empty/error as meaningful states. Keep previously confirmed data visible during background refresh when appropriate. Do not present pending or optimistic work as committed; roll back on failure and reconcile uncertain writes before retrying.
- Preserve a single intent for repeated submissions when the contract offers idempotency. Disable accidental duplicate input while pending without assuming disabled buttons provide server guarantees. Retry only operations that can be safely repeated. Never blind-retry non-idempotent actions after a response loss.

## API and browser boundaries

Use the established typed client and shared contract types. Map network, unauthorized, denied, invalid, conflict and server failures according to the API. Never expose internal exception text, session tokens, secrets or privileged identifiers in client logs. Use the project's authentication lifecycle and cookie/token strategy; do not introduce insecure storage or weaken server checks. Scope data and cache keys to the appropriate user/resource. Treat route params, file metadata, rich text and streamed content as untrusted input.

For forms, use semantic fields and validation that matches the server contract. Show safe field/action errors; retain input where useful after rejection. For uploads, follow reservation, direct transfer and completion semantics when provided; distinguish transfer progress from backend processing. For real-time flows, isolate connection lifecycle from visual components, model disconnect/reconnect and close subscriptions, tracks and sockets deterministically. Follow server authority for outcomes, billing, permissions and resource ownership.
