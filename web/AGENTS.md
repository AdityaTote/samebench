# Samebench web client · Next.js / TypeScript

Follow root `AGENTS.md` and read `.agents/skills/frontend-engineering/SKILL.md`. Place this file at the actual Next.js application root. The `web/` name is provisional; do not create or rename an application simply to match it.

## Read before implementation

- `docs/samebench-desk/api/README.md` and the exact relevant authentication, workspace, source, session, result and usage contracts.
- `docs/samebench-tutor/api.md` for signaling/media; `docs/contracts.md` for the end-to-end flow and `docs/decisions.md` for implementation gaps.
- Existing frontend manifests, router structure, typed client, design system and the user's approved UI references. Preserve the selected Samebench design rather than replacing it with generic components.

## Implementation

- Consume Desk as the public HTTP API. Reuse the typed client and the documented response/error shapes, authorization and refresh behavior. Keep provider API keys, signing logic and privileged database access server-side. Client checks assist UX but never substitute for server authorization.
- Preserve the one-workspace-to-many-sources/sessions model. Distinguish a source's progress from active searchable availability. For uploads, obtain the scoped reservation, upload via the direct storage protocol, and complete through Desk; upload completion does not imply search readiness.
- Make Join explicit. Retry interrupted admission using the same idempotency intent; do not create a new session on refresh or reconnect. Connect directly to Tutor using its signaling and WebRTC/media contracts. Keep microphone permissions, connection state, interruption, reconnect, confirmed closure and resource cleanup visible and predictable. Do not relay media through Desk or calculate authoritative usage on a client-only timer.
- Show confirmed results independently as they become available; avoid hiding valid work because another job failed. Preserve learner-edited titles and separate processing, failure and retry states. Teaching memory remains private unless the API expressly makes it learner-facing.
- Follow the established Next.js router, TypeScript strictness, components, design tokens and data/state conventions. Keep browser-only logic in appropriate client boundaries. Use accessible controls, responsive layouts and explicit loading, empty, denied, processing and transient-disconnect states. Do not fabricate source content, citations, successful operations or placeholder data in production.

## Verify

Use the actual package manager, lockfile and scripts from the app's `package.json`. Run configured lint, typecheck, tests and build. Test keyboard navigation, responsive views, authentication expiry, retry/duplicate prevention, direct upload lifecycle, permission rejection, join/reconnect/hangup and independently available results. Verify browser integration against real local contracts where possible; label mocked API, media and provider checks.
