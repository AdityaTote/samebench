"use client";

import { AudioLines, ChevronRight } from "lucide-react";
import Link from "next/link";
import { SessionReview } from "@/components/sessions/review";
import { Failure } from "@/components/ui";
import { formatDuration, useSession, useSessions } from "@/hooks/sessions";
import { useCall } from "@/providers/call";
import { type Session, sessionPath, terminal } from "@/sdk/sessions";
import { workspacePath } from "@/sdk/workspaces";

const sessionDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const labels: Record<Session["status"], string> = {
  created: "Created",
  connecting: "Connecting",
  active: "In progress",
  reconnecting: "Reconnecting",
  ended: "Ended",
  failed: "Failed",
};

export function SessionRows({ entries }: { entries: Session[] }) {
  return (
    <ul className="panel">
      {entries.map((entry) => (
        <li className="row" key={entry.session_id}>
          <Link
            className="flex min-w-0 grow items-center gap-3 rounded-control"
            href={sessionPath(entry.workspace_id, entry.session_id)}
          >
            <span className="tile voice">
              <AudioLines size={19} />
            </span>
            <div className="min-w-0 grow">
              <strong className="block">
                {entry.title ?? "Untitled session"}
              </strong>
              <p className="meta">
                {sessionDate.format(new Date(entry.created_at))} ·{" "}
                {labels[entry.status]}
                {terminal(entry.status) && entry.duration_seconds !== null
                  ? ` · ${formatDuration(entry.duration_seconds)}`
                  : ""}
              </p>
            </div>
            <ChevronRight size={17} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function RecentSessions({ workspace }: { workspace: string }) {
  const query = useSessions(workspace);
  const entries = query.data?.pages[0]?.items.slice(0, 3);
  return (
    <section>
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2>Recent sessions</h2>
        <Link
          className="text-link"
          href={`${workspacePath(workspace)}/sessions`}
        >
          View all <span aria-hidden="true">→</span>
        </Link>
      </header>
      {query.isPending && <output>Loading sessions…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {entries &&
        (entries.length ? (
          <SessionRows entries={entries} />
        ) : (
          <p className="panel muted p-5">No sessions yet.</p>
        ))}
    </section>
  );
}

export function SessionHistory({ workspace }: { workspace: string }) {
  const query = useSessions(workspace);
  const entries = query.data?.pages.flatMap((page) => page.items);
  const path = workspacePath(workspace);
  return (
    <div className="page-stack">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1>Sessions</h1>
        <Link href={`${path}/sessions/new`} className="button lesson">
          <AudioLines size={18} />
          Start session
        </Link>
      </header>
      {query.isPending && <output>Loading sessions…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {entries &&
        (entries.length ? (
          <SessionRows entries={entries} />
        ) : (
          <div className="panel grid gap-2 p-8">
            <h2>No sessions yet</h2>
            <p className="muted">
              Set up a session when a source is ready to use.
            </p>
          </div>
        ))}
      {query.hasNextPage && (
        <button
          className="button secondary justify-self-start"
          type="button"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more sessions"}
        </button>
      )}
    </div>
  );
}

export function SessionDetail({
  workspace,
  id,
}: {
  workspace: string;
  id: string;
}) {
  const query = useSession(workspace, id);
  const { state } = useCall();
  const entry = query.data;
  if (!entry)
    return query.error ? (
      <Failure error={query.error} retry={() => void query.refetch()} />
    ) : (
      <output>Loading session…</output>
    );
  const local = state.phase !== "idle" && state.id === id;
  return (
    <div className="page-stack max-w-[736px]">
      <Link
        href={`${workspacePath(workspace)}/sessions`}
        className="text-link justify-self-start"
      >
        ← Sessions
      </Link>
      {terminal(entry.status) ? (
        <SessionReview
          entry={entry}
          status={labels[entry.status]}
          date={sessionDate.format(new Date(entry.created_at))}
        />
      ) : (
        <>
          <header>
            <h1>{entry.title ?? "Untitled session"}</h1>
            <p className="muted mt-1">
              {sessionDate.format(new Date(entry.created_at))}
            </p>
          </header>
          <section className="panel grid gap-3 p-5">
            <h2>{labels[entry.status]}</h2>
            <Link
              className="button lesson justify-self-start"
              href={`${sessionPath(workspace, id)}/live`}
            >
              {local ? "Return to call" : "Open session connection"}
            </Link>
          </section>
        </>
      )}
    </div>
  );
}
