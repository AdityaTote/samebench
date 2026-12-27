# Application structure

Use the existing web/ package with Bun, Biome, strict TypeScript, the @/* alias, Next.js App Router and Tailwind v4. The inspected checkout has Next 16.5.3, React 19.3.1, Tailwind 4.3.3, cacheComponents and partialPrefetching. Keep its configured build pipeline. Read the installed Next guidance before editing. From web/, add missing packages with Bun following the lockfile.

```sh
bun add axios @tanstack/react-query lucide-react
# Only if separate parts of the UI need shared transient state
bun add zustand
```

Use native form semantics. Add a schema validator such as Zod where runtime decoding benefits from it. Consider React Hook Form if multi-step validation grows complex. Use a safe Markdown renderer for reports and disable raw HTML. A headless dialog primitive is useful if the app lacks accessible focus management. Avoid unused dependencies.

## Suggested tree

```text
web/
  public/brand/samebench.svg
  src/
    app/
      layout.tsx                    root fonts, metadata, global CSS
      globals.css
      (auth)/
        sign-in/page.tsx
        sign-up/page.tsx
        onboarding/page.tsx
        ...                         registered Google return pages
      (desk)/
        layout.tsx                  persistent shell
        page.tsx                    Home
        loading.tsx
        error.tsx                   client error boundary
        settings/page.tsx
        workspaces/
          new/page.tsx
          [workspaceId]/
            page.tsx
            settings/page.tsx
            sources/{page.tsx,new/page.tsx}
            notes/page.tsx
            sessions/
              page.tsx
              new/page.tsx
              [sessionId]/{page.tsx,live/page.tsx}
    components/
      ui/                           Button, Field, Dialog, Menu, Status, Tabs
      shell/                        AppShell, Rail, WorkspaceTree, Header, Drawer
      auth/  onboarding/  workspaces/  sources/
      sessions/  voice/  reports/  settings/
    providers/                      browser services, auth lifecycle, query cache
    hooks/
      auth/  profile/  workspaces/  sources/  sessions/  results/  usage/  voice/
    sdk/
      index.ts                      SamebenchSDK composition and exports
      http/                         desk, refresh, storage, signaling, errors
      services/                     auth, profile, workspaces, sources,
                                    sessions, results, usage, voice
      contracts/                    wire types and runtime decoders per domain
    config/                         validated public origins, timeout defaults
    state/                          optional transient UI stores
    lib/
      query/                        query client, keys, retry policy
      voice/                        peer, audio, controls, teardown
      format/                       dates, duration, bytes
    styles/theme.css
  tests/                            integration and browser flows
```

Braces denote separate entries. Create files as they acquire a real caller. Keep unit tests near their feature if that matches the checkout.

## Server and client boundaries

Keep page.tsx, layouts, headings, shell frames, reading layout and static illustrations as Server Components by default. Route files compose screen components. With Cache Components, keep request-time route access below an appropriate Suspense boundary. Pass serializable IDs across the boundary. A client provider can accept already rendered server children. It does not need to import the entire page. A module imported by a client entry participates in the client bundle even without its own directive.

| Server composition | Smallest useful client entry |
| --- | --- |
| RootLayout, fonts, metadata | Providers, one browser QueryClient and one SDK per authenticated browser scope |
| DeskLayout, rail frame, breadcrumb slots | AuthGate, WorkspaceTree, mobile drawer, account and usage controls |
| SignInScreen and intro | CredentialForm, GoogleButton, callback exchange |
| WorkspaceScreen | WorkspaceHeadingData, LessonAction, RecentSessions and SourceList where protected data or events are needed |
| PrejoinScreen and LiveScreen | MicCheck, JoinForm, CallController and its control subtree |
| ReviewScreen, reader frame | ReportQuery, MarkdownReader when fed client data, transcript pagination and interactive tabs |

Never access window or create a peer during module evaluation or server rendering. Instantiate browser integrations after mounting or in event handlers. Keep server-side request state isolated. The bearer lives in browser memory, so protected data comes from authenticated client queries after bootstrap. Server-render a safe skeleton for these areas. A server layout cannot infer a valid session from browser memory. Avoid shared caching of learner data.

## Data flow and lifetime

```text
WorkspaceList → useWorkspaces → sdk.workspaces.list → Desk Axios → Desk
JoinButton → useJoinSession → sdk.sessions.join → Desk grant
CallController → sdk.voice.connect → isolated signaling → Tutor WebRTC
```

- TanStack Query owns profile, workspaces, sources, sessions, reports and usage. Scope keys by account and resource. Pass AbortSignal through to Axios. Use opaque next_cursor with useInfiniteQuery. Do not mirror fetched arrays in Zustand.
- URL owns workspace, session, review view and shareable filters. Use local state for one form or dialog. Context or a scoped Zustand store can own a shared drawer, captions preference or dock display. Keep sockets, microphone tracks, audio elements and grant tokens in a controller with deterministic teardown.
- Create, patch or delete reconciles the detail and invalidates affected collections. Source writes refresh source lists and eligibility. Join and close invalidate sessions and usage. Results invalidate workspace artifacts. Reset account-scoped state on logout or account change.
- Keep access tokens out of query data and mutation results. Auth methods should consume token responses privately and return a public identity. Hand grants and signed URLs straight to controllers. Return only safe IDs/status from cacheable mutations. Avoid persisting sensitive query caches.
- Start with 30 s freshness for stable lists. Recheck session, usage and source eligibility around actions. Treat these timings as adjustable. Do not retry mutations by default.

See [SDK example](examples/sdk.ts), [retry rules](examples/retry.ts) and [component boundary example](examples/workspace.md).
