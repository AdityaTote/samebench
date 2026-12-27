# Verification checklist

Run from `web/` using the locked dependencies:

```sh
bun run lint
bun run typecheck
bun run test
bun run build
```

Run the isolated Chromium journey using the phase and service setup in [web/README.md](../../web/README.md). Keep fixture mode test-only. Record actual commands and outcomes in [PROGRESS.md](PROGRESS.md).

- [ ] Compare 1440 × 960 and 390 × 844 renders after fonts load with the matching references. Also check 320, 768, 1024 and 1280 widths, zoom, long workspaces, multilingual filenames, keyboard-only navigation, drawer focus, dialog dismissal, reduced motion and safe-area padding.
- [ ] No client directive in whole pages for a single event. No protected content during restoration. Server render succeeds without window or storage. No duplicate SDK, QueryClient or renewal from rerenders.
- [ ] Sign-up, sign-in, Google cancellation, existing-account link, onboarding, expired cookie, network failure, cross-tab logout. Ten concurrent 401 responses cause one in-tab renewal. A revoked login clears state. A delayed old response cannot restore a signed-out user.
- [ ] Verify Authorization and cookies never reach the wrong origin. Test 422 field errors, Retry-After, abort on navigation, malformed data, 404 ownership, stale pagination and 409 idempotency conflicts. Confirm no auth, grants or transcript text in logs, persistent storage or query devtools dumps.
- [ ] Empty → create → edit → delete. Test response loss using the same key. Confirm list and sidebar converge. Test signed PUT, expired upload, duplicate completion, processing and failed replacement with an old searchable version.
- [ ] No admission on setup, refresh or Back. Exercise missing mic, permission denial, double Join, active call, exhausted allowance, interruption, reconnect, expired grant and lost end confirmation. Verify only one session, stopped tracks and no leaked audio. Use a real browser/Tutor pair to verify playback and timing.
- [ ] Transcript ready while report pending. Report ready while another job fails. Pagination, citation visibility, safe Markdown, no fabricated actions or private observations.
- [ ] Record checks as passed, failed, fixture-only or unverified. Include changed files and the next concrete step. Keep screenshots free of real credentials and private learner content.
