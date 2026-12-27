---
name: frontend-engineering
description: Design, implement, debug, review and verify React, Next.js and TypeScript frontends. Use for components, routes, forms, design systems, API integration, state, accessibility, responsive behavior and browser-based workflows.
---

# Frontend engineering

## 1. Establish the user outcome

Read the applicable project instructions, approved design, closest working feature and relevant API contract. Inspect manifests, router, UI components, state/data patterns and existing tests. Trace the main user action from initial view to observable server result. Identify permissions, loading, empty, invalid, failure and retry cases; include cancellation and cleanup for long-running or real-time operations.

For a bug, reproduce the smallest failure and find the first divergence before editing. For an implementation, identify what must work, what must fail safely and what must remain unchanged. Do not invent backend contracts, screen requirements or business rules. Raise material conflicts and agree breaking changes instead of quietly changing them.

## 2. Read the relevant references

| Work | Read |
| --- | --- |
| Routing, React components, TypeScript, state, server/client separation or API integration | [Architecture and data](references/architecture.md) |
| Layout, design-system work, interaction, forms, responsive behavior or accessibility | [UI and interaction](references/interaction.md) |
| Debugging, tests, browser workflows, release checks or any implemented change | [Verification](references/verification.md) |

## 3. Implement the whole path

- Preserve the project's established routing, types, package manager, design tokens, components and backend boundaries. Prefer a small coherent component or hook over a generic abstraction. Extract shared code only when callers share a stable responsibility.
- Keep state at the narrowest correct owner; derive values instead of storing copies. Make async transitions explicit, prevent stale responses from winning and release subscriptions, controllers, streams and event listeners on cleanup.
- Use real typed requests and decode external input where the project boundary requires it. Keep credentials and privileged decisions on the server. Do not simulate success in production, hardcode example data or bypass failures to make a demo look complete.
- Keep the interface understandable without decorative filler. Make the primary action clear, include accessible names and focus behavior, and handle keyboard, touch, narrow screens and actual data lengths. Respect the user's approved design rather than restyling unrelated pages.
- Explain API/contract changes and affected callers before implementing them. Use scoped changes, no unnecessary dependencies and no unrelated rewrites. Keep test fakes in tests and never alter production validation just to pass checks.

## 4. Prove the result

Inspect the final diff for unrelated changes, type escapes, insecure browser exposure and regressions. Run the actual configured format/lint, typecheck, tests and build from the affected package. Check the affected workflow in a browser if available, including the most consequential failure and preserved behavior. Distinguish fixture tests from real integration. Report actual checks, results, user-visible changes and unverified paths.
