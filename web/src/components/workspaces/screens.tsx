"use client";

import {
  AudioLines,
  BookOpen,
  ChevronRight,
  Plus,
  SlidersHorizontal,
} from "lucide-react";
import Link from "next/link";
import { RecentSessions } from "@/components/sessions/history";
import { SourceName, SourceStatus } from "@/components/sources/list";
import { Failure } from "@/components/ui";
import { useWorkspaceReports } from "@/hooks/results";
import { useSources } from "@/hooks/sources";
import { useProfile, useWorkspace, useWorkspaces } from "@/hooks/workspaces";
import { sessionPath } from "@/sdk/sessions";
import { workspacePath } from "@/sdk/workspaces";

export function Home() {
  const profile = useProfile();
  const query = useWorkspaces();
  const workspaces = query.data?.pages.flatMap((page) => page.items);
  return (
    <div className="page-stack">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1>
            {profile.data?.display_name
              ? `Welcome, ${profile.data.display_name}`
              : "Welcome to Samebench"}
          </h1>
          <p className="muted mt-1">
            Pick up where you left off, or start something new.
          </p>
        </div>
        <Link className="button" href="/workspaces/new">
          <Plus size={18} />
          New workspace
        </Link>
      </div>
      <section aria-labelledby="workspace-list-title">
        <h2 id="workspace-list-title" className="mb-4">
          Your workspaces
        </h2>
        {query.isPending && <output>Loading workspaces…</output>}
        {query.error && (
          <Failure error={query.error} retry={() => void query.refetch()} />
        )}
        {workspaces?.length === 0 && (
          <div className="panel grid justify-items-center gap-4 px-5 py-14 text-center">
            <span className="tile">
              <BookOpen size={21} />
            </span>
            <h2>Make room for your first lesson</h2>
            <p className="muted">
              Create a workspace to bring your sources, goals and sessions
              together.
            </p>
            <Link className="button mt-1" href="/workspaces/new">
              <Plus size={18} />
              Create a workspace
            </Link>
          </div>
        )}
        {workspaces && workspaces.length > 0 && (
          <ul className="grid gap-4 min-[700px]:grid-cols-2">
            {workspaces.map((workspace) => (
              <li className="panel" key={workspace.workspace_id}>
                <Link
                  className="grid min-h-32 min-w-0 grid-cols-[1fr_auto] items-center gap-2 rounded-panel p-5 hover:bg-selected"
                  href={workspacePath(workspace.workspace_id)}
                >
                  <span className="tile voice">
                    <BookOpen size={19} />
                  </span>
                  <ChevronRight size={18} />
                  <span className="col-span-2 min-w-0 grow">
                    <strong className="block font-reading text-lg text-board">
                      {workspace.title}
                    </strong>
                    {workspace.learning_objective && (
                      <span className="meta line-clamp-2 [overflow-wrap:anywhere]">
                        {workspace.learning_objective}
                      </span>
                    )}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {query.hasNextPage && (
          <button
            className="button secondary mt-4"
            type="button"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
          >
            {query.isFetchingNextPage ? "Loading…" : "Load more workspaces"}
          </button>
        )}
      </section>
    </div>
  );
}

export function WorkspaceOverview({ id }: { id: string }) {
  const query = useWorkspace(id);
  const sources = useSources(id);
  const workspace = query.data;
  const path = workspacePath(id);
  if (!workspace)
    return query.error ? (
      <Failure error={query.error} retry={() => void query.refetch()} />
    ) : (
      <output>Loading workspace…</output>
    );
  return (
    <div className="page-stack">
      <header className="flex items-start justify-between gap-3">
        <div>
          <h1>{workspace.title}</h1>
          {workspace.learning_objective && (
            <p className="muted mt-1 whitespace-pre-wrap">
              {workspace.learning_objective}
            </p>
          )}
        </div>
        <Link
          className="icon-button"
          href={`${path}/settings`}
          aria-label="Edit workspace"
          title="Edit workspace"
        >
          <SlidersHorizontal size={21} />
        </Link>
      </header>
      <section className="lesson-panel">
        <p className="eyebrow">Your learning bench</p>
        <div className="flex items-center gap-4 text-board">
          <AudioLines size={30} />
          <h2 className="text-2xl">Prepare for a lesson</h2>
        </div>
        <p className="muted">
          Bring in a source and use it to guide a live lesson.
        </p>
        <Link
          href={`${path}/sessions/new`}
          className="button lesson justify-self-start"
        >
          <AudioLines size={18} />
          Start session
        </Link>
      </section>
      <div className="overview-grid">
        <RecentSessions workspace={id} />
        <section>
          <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2>Sources</h2>
            <Link className="text-link" href={`${path}/sources`}>
              View all <span aria-hidden="true">→</span>
            </Link>
          </header>
          {sources.isPending && <output>Loading sources…</output>}
          {sources.error && (
            <Failure
              error={sources.error}
              retry={() => void sources.refetch()}
            />
          )}
          {sources.data?.pages[0]?.items.length === 0 && (
            <p className="panel muted p-5">No sources yet.</p>
          )}
          {sources.data?.pages[0]?.items.length ? (
            <ul className="panel">
              {sources.data.pages[0].items.slice(0, 3).map((source) => (
                <li className="row flex-wrap" key={source.source_id}>
                  <SourceName source={source} />
                  <SourceStatus source={source} />
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      </div>
      <LatestNotes workspace={id} />
    </div>
  );
}

function LatestNotes({ workspace }: { workspace: string }) {
  const query = useWorkspaceReports(workspace);
  const latest = query.data?.pages[0]?.items[0];
  return (
    <section>
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2>Latest notes</h2>
        <Link className="text-link" href={`${workspacePath(workspace)}/notes`}>
          View notes <span aria-hidden="true">→</span>
        </Link>
      </header>
      {query.isPending && <output>Loading notes…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {latest ? (
        <Link
          className="panel block p-5 font-semibold [overflow-wrap:anywhere]"
          href={`${sessionPath(workspace, latest.session_id)}?view=notes`}
        >
          {latest.title ?? "Untitled session"}
        </Link>
      ) : (
        query.data && <p className="panel muted p-5">No published notes yet.</p>
      )}
    </section>
  );
}
