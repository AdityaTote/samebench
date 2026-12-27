# Boundaries and diagnostics

## HTTP and authorization

For each entry point identify the authenticated principal, requested resource, permitted action and fields the caller may change. Derive identity from verified credentials. Scope reads, writes, retrieval and cache keys to the authorized owner or tenant. Recheck access where a background job resolves a reference. Test substitution of another owner's valid ID and confirm no data or side effect escapes.

Register routes and attach middleware in the router. Put authentication, request correlation and common limits in middleware. Decode, normalize and validate the allowed request fields in the handler. Enforce resource access and business preconditions in the use case. Use atomic conditions for checks that can change concurrently.

Map domain errors to the established transport contract. Return a stable code, concise safe message and correlation identifier where supported. Keep raw exceptions and provider responses internal. Match the protocol for streaming, redirects and callbacks.

## Untrusted inputs

- For sign-in and account linking, verify intent, callback state and session binding. Apply the chosen protocol's replay and token checks through maintained libraries. Require proof of control before associating identities.
- For uploads, verify size, actual type and object ownership. Restrict storage permissions and parser resources. Use server-generated keys, bounded extraction and safe paths. Treat filenames and extracted text as data.
- For remote imports, restrict schemes and destinations. Apply network egress restrictions, validate resolution and redirects at connection time, and bound time, redirects and bytes. Keep credentials scoped to their intended destination.
- Bind SQL values as parameters. Allowlist identifiers that cannot be bound. Select response fields explicitly. Test that injected fields cannot alter ownership or privileged state.

## Configuration

Read deployment credentials, endpoints and environment overrides from the environment or secret store. Put non-secret policy defaults such as timeouts, model options and retry limits in version-controlled configuration. Define precedence once, validate typed settings at startup and fail with the setting name alone. Update example files with safe placeholders. Keep secrets out of source, images, prompts, traces and error messages.

## Make failures traceable

Issue a request ID at ingress. Accept existing IDs only from trusted sources after validating length and format. Return it in `X-Request-ID` where supported. Carry it through context and job metadata. Propagate standard trace context across process boundaries. Keep a stable job ID across retries and record the attempt separately.

Use compact timestamp-first, level-second local logs and structured production records. Log receipt and completion with service, request ID, method, route template, status and elapsed time. Use debug for validation, business stages and response preparation. Record meaningful state changes at info, degraded recovery at warn and a terminal failure once at error.

Preserve the failing operation, safe cause, code and origin when wrapping errors. A logging call's line number may only point to the handler. Include a stack for unexpected exceptions. Exclude bodies, private text, secrets, signed URLs and authorization headers. Use bounded metric labels, keeping individual IDs in logs or traces.

Check two overlapping requests. Filtering either ID must reconstruct its stages, outcome and duration without capturing the other's data.
