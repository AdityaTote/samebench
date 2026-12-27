# Screen map

Numbers match both PNG directories. Routes are proposed App Router URLs. W means /workspaces/[workspaceId] and S means W/sessions/[sessionId]. Fetch by owned IDs and check workspace membership when a session ID comes from a deep link.

| Images | URL or state | Components and behavior |
| --- | --- | --- |
| 01, 02 | /sign-in, /sign-up | AuthFrame, CredentialForm, GoogleButton. Validate fields. Handle rejected credentials, existing account, LINK_REQUIRED and provider cancellation. Offer password sign-in before linking. |
| — | Google callback pages | Use the registered sign-in and link return URLs. Show a short verification state, preserve the intended operation and handle denial or stale state. Strip query parameters after capture. |
| 03, 04 | /onboarding | ProfileStep collects display name, preferred language and optional avatar. TeachingStep collects depth, pace and example style. Keep both steps in form state, allow Back and submit once. Only route forward when Desk confirms. |
| 05, 06 | / | Restore auth, resolve onboarding, then show WorkspaceList. Separate initial loading, empty and retry. The tree and list share one query. |
| 07, 21 | /workspaces/new, W/settings | WorkspaceForm handles title, learning objective and custom instructions. Save using create or patch. Deletion requires confirmation, then remove scoped caches and return home. |
| 08, 26 | W and navigation | WorkspaceHeader, LessonAction, RecentSessions, SourceList, LatestNotes. Populate a next topic only from learner-facing data. Otherwise show the objective or an appropriate first action. Start session opens setup. No session is created yet. |
| 09, 27, 28 | W/sources | SourceList, SourceRow, SourceMenu and ConfirmDialog. Include upload pending, queued, processing, ready and failed. Show version availability separately. Support rename, replace and removal. Empty leads to Add source. |
| 10, 22, 25 | W/sources/new | SourceForm switches file, link including YouTube, or pasted text. Preserve form state per mode. Include transfer cancellation, validation, retry and completion uncertainty. |
| 11 | W/sessions | SessionList with cursor paging, nullable title fallback, duration when known, open review or resume eligible call. Suppress new joins while admission is pending. |
| 12, 13 | W/sessions/new | PrejoinForm, MicCheck, UsageHint and JoinButton. Show no searchable source, blocked or missing mic, unavailable device, expired plan and active session. Request permission from an explicit learner gesture. Release preview tracks on exit. |
| 14, 15 | S/live | CallController, ConnectionState, LivePhrase, SourceDrawer and CallDock. Show connecting, active, muted, reconnecting, ending, ended and failed states. Elapsed display is advisory. The visual waveform is illustrative. Use real audio levels or a static indicator. |
| 16, 17, 18, 23 | S?view=summary, notes or transcript | ReviewTabs, ReportReader, TranscriptList and ReportStatus. Make each tab independently available. Present empty, processing, failed and partial output honestly. Render returned reference metadata only. Hide unsupported citation links. |
| 19 | W/notes | WorkspaceArtifacts links to the selected session's notes tab. Notes are read-only generated reports. No private memory or invented note editor. |
| 20, 24 | /settings and /settings?view=usage | ProfileForm, TeachingPreferences, AvatarUpload, LinkGoogle, Logout, UsageSummary and UsageEvents. Profile reset clears profile data according to Desk. Keep account deletion distinct. Show the assigned plan and returned allowance. No invented checkout. |

## Important transitions

1. New account → profile → teaching preferences → empty Home → create workspace → add first source → wait until searchable → setup → explicit Join.
2. Returning learner → Home → workspace → session → available summary, notes or transcript. Refreshing review never starts a call.
3. Lost connection → retain original session → get fresh grant within server deadline → resume or reconcile the final session. End stays reachable while reconnecting.
4. Expired browser session → one coordinated refresh → resume eligible requests. If revoked, clear private state and return to sign-in with a validated local return path.

The images show selected states. Add adjacent loading, empty, disabled, failure and narrow-screen variants using the same controls. Desk, Tutor and returned data determine which actions can run.
