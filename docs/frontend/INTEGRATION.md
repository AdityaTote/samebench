# Browser integration

Read docs/samebench-desk/api/shared.md, the owning module contracts and docs/samebench-tutor/api.md. Use [the route inventory](desk-routes.md) for navigation. The Go router and Pydantic handler are useful checks on the wire format. Resolve mismatches explicitly.

## HTTP boundaries

| Client | Credentials | Initial timeout recommendation |
| --- | --- | --- |
| Desk | Validated fixed Desk origin, relative routes, withCredentials for cookie flows, Bearer access token on protected calls only | 15 s |
| Auth refresh | Same trusted origin and cookies, no recursive interception | 10 s |
| Storage PUT | Only the signed upload URL, raw bytes and required headers. No Desk credentials or interceptors | 120 s, adjust for large files and expose Cancel |
| Tutor signaling | Trusted signaling URL returned by Desk, single-use join bearer only, no cookies | Within the remaining grant and connection deadline |

Make separate Axios instances. Reject unexpected origins and absolute URL overrides on Desk. Use public configuration only for public origins. Secrets remain server-side. Decode Desk responses as {status, message, data}. Branch on HTTP status and data.code, surface field issues from data.fields, permit null data and empty items. Preserve safe request IDs when readable. Never serialize a raw Axios error into logs. Check browser CORS, including exposure of Retry-After and X-Request-ID if needed. Verify Tutor routing and object store PUT preflight in the actual environment.

## Login and renewal

Desk's authentication.md defines a short-lived browser login with a one-day access token in memory and a rotating __Host-sb_refresh Secure HttpOnly SameSite=Lax cookie. Use the actual expires_in. A script running in the origin could read tokens saved in localStorage. Keep login persistence through the cookie. Restrict localStorage to harmless choices such as a collapsed rail. Do not store tokens, OAuth codes, session content or signed links there.

1. The browser provider starts in restoring state. On a protected reload, serialize one credentialed POST /api/v1/auth/refresh. Gate queries until identity is known. On unauthenticated refresh show sign-in. On temporary network loss offer recovery without claiming logout.
2. A successful sign-in, signup or OAuth callback installs the token in a private closure and routes by onboarding. The Desk request interceptor reads the current token immediately before sending. Stamp protected requests with an auth generation.
3. On protected 401 check the generation. Reuse an already renewed token or share one refresh promise, clearing the promise in finally. Serialize across tabs using a same-origin Web Lock where supported. Coordinate logout without broadcasting credentials. A refresh must never renew itself. Exclude auth errors, aborted work, OAuth callbacks, storage and signaling. Replay at most once for eligible safe reads or contract-protected operations after verifying the same user and intent. Reconcile uncertain writes.
4. On logout increment the generation, abort work and close media. Clear in-memory credentials and account state, cancel and clear private queries, revoke via Desk logout and notify other tabs. Ignore stale refresh completions. Make a failed server revocation visible with retry.
5. Google sign-in uses the returned URL for top-level navigation. The registered Next GET callback captures code and state, cleans the URL and performs the matching Desk POST with cookies once. Deduplicate callbacks across component remounts. Linking starts in Settings with password confirmation and preserves the authenticated identity through redirect and refresh. Handle 409 LINK_REQUIRED without merging accounts.

## Retry ownership

Axios handles token renewal, timeouts, cancellation and normalized errors. TanStack Query owns transient retries for eligible read queries. Use up to two retries with bounded exponential delay and jitter. Honor Retry-After for 429 and 503, including an HTTP date. For long delays show a retry time and suspend polling. Never let an Axios retry plugin multiply Query attempts. Skip retries on cancellation, validation, auth failure, forbidden access, unknown resource or state conflicts. Disable automatic retries for OAuth operations, user writes, transfers and signaling even when an operation starts with GET.

Create a UUID at the beginning of an intent, outside the mutation function. Send Idempotency-Key on workspace creation, source creation, upload reservations including avatars, replacement and session creation. Reuse the same key and body for a lost response within Desk's 24-hour window. Keep keys through manual retry. If reload recovery is needed, retain only an opaque intent ID scoped to the account and action, without source text or credentials. A changed submission gets a new key. On 409 IDEMPOTENCY_CONFLICT reconcile before proceeding. Never auto-repeat Join on page mount.

## Sources

- File → calculate base64 SHA-256 over bytes → reserve with filename, mime_type, size_bytes and checksum_sha256 → isolated PUT with returned headers → complete the exact source_id and version, no body. A 202 means queued. A replay may return 200. Reconcile an ambiguous PUT or completion before starting a new reservation. Avatar reservations instead return an avatar_upload_token consumed by the profile write.
- URL and YouTube use input_kind=url and url. Pasted content uses input_kind=paste and text. Preserve original whitespace. Desk decides how to store a large paste. Never send bucket keys from a form.
- Poll every 3 seconds while queued or processing, with no overlap. Refresh relevant pages or IDs. Stop on terminal state, deletion or unmount. Pending upload requires browser completion. Keep target_status separate from is_searchable, latest_is_searchable and active_version. A previous version can still support a call when replacement fails.

## Voice and review

1. Setup checks microphone access and permits a learner instruction. Explicit Join sends initial_instruction when supplied. Handle NO_READY_SOURCE, VOICE_LIMIT_REACHED, PLAN_EXPIRED and CALL_IN_PROGRESS. If SESSION_ALREADY_STARTED is returned, reconcile the owned session. Desk authorizes admission.
2. Transfer the grant directly to a controller mounted across setup → live navigation. Do not put the grant into URL, browser storage or cache. Negotiate a complete WebRTC offer with the chosen compatible browser SDK using POST to voice.signaling_url with {type:"offer",sdp}. Expect a direct answer and pc_id. No Desk envelope. Never pass the Desk bearer here. Validate audio playback and the data channel in a real browser before enabling features.
3. Handle playback.segment and playback.cancel. Send playback.progress only for confirmed played segments correlated to the response. Received text alone proves no playback. Do not simulate captions, interruption or speech state. The Tutor contract flags browser playback correlation as needing integration verification.
4. On a drop keep the same session and budget. Ask Desk for a fresh join-token within its deadline. Never resend a consumed grant. Stop on RECONNECT_EXPIRED or SESSION_NOT_JOINABLE. End sends call.hangup with a unique request_id. Await call.ended or reconcile via GET session. Stop local capture promptly and clean up tracks, audio, peer, timers, listeners and outstanding requests. Elapsed UI time never settles usage.
5. Read post-call, transcript and artifacts independently. Paginate transcript by sequence, respecting interruptions and citations. Display available results even while other jobs run. Render detailed_notes_md safely. Workspace Notes reads the workspace artifact collection. Stop polling completed jobs. There is no general editor, retry-job endpoint or private teaching-memory view in this API.

## Engineering references

- [Next.js server and client boundaries](https://nextjs.org/docs/app/getting-started/server-and-client-components)
- [Tailwind theme variables](https://tailwindcss.com/docs/theme)
- [Axios interceptors](https://axios-http.com/docs/interceptors)
- [TanStack Query retries](https://tanstack.com/query/latest/docs/framework/react/guides/query-retries)
- [OWASP browser storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/HTML5_Security_Cheat_Sheet.html)
