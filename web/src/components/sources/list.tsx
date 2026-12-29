"use client";

import {
  CheckCircle2,
  Clock3,
  FileText,
  Link2,
  MoreHorizontal,
  Plus,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { Dialog } from "@/components/confirm-dialog";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction } from "@/hooks/actions";
import { useSources, useSourceWrites } from "@/hooks/sources";
import { useWorkspace } from "@/hooks/workspaces";
import type { Source } from "@/sdk/sources";
import { workspacePath } from "@/sdk/workspaces";

const statuses: Record<Source["target_status"], string> = {
  pending_upload: "Upload incomplete",
  queued: "Queued",
  processing: "Processing",
  ready: "Ready",
  failed: "Processing failed",
  cancelled: "Cancelled",
  retired: "Retired",
};

export function SourceStatus({ source }: { source: Source }) {
  const failed =
    source.target_status === "failed" || source.target_status === "cancelled";
  const ready = source.target_status === "ready" && source.latest_is_searchable;
  const Icon = ready ? CheckCircle2 : failed ? TriangleAlert : Clock3;
  return (
    <div className="text-[.8125rem]">
      <p
        className={`flex items-center gap-1.5 font-semibold ${ready ? "text-board" : failed ? "text-danger" : "text-waiting"}`}
      >
        <Icon size={15} />
        {source.target_status === "ready" && !ready
          ? "Not searchable"
          : statuses[source.target_status]}
      </p>
      {failed &&
        (source.error_code === "INSUFFICIENT_COVERAGE" ||
          source.error_code === "NO_EVIDENCE") && (
          <p className="muted">
            Some content could not be read. Replace unclear images or diagrams
            with text and upload the revised file.
          </p>
        )}
      {source.is_searchable && !source.latest_is_searchable && (
        <p className="muted">
          Version {source.active_version} is still searchable
        </p>
      )}
    </div>
  );
}

export function SourceName({ source }: { source: Source }) {
  const Icon = source.input_kind === "url" ? Link2 : FileText;
  return (
    <>
      <span className="tile">
        <Icon size={19} />
      </span>
      <div className="min-w-0 grow">
        <strong className="block">{source.title}</strong>
        <p className="meta">
          {source.input_kind === "paste"
            ? "Pasted text"
            : source.input_kind === "url"
              ? "Link"
              : "File"}{" "}
          · Version {source.target_version}
        </p>
      </div>
    </>
  );
}

function SourceRow({ source }: { source: Source }) {
  const [mode, setMode] = useState<"rename" | "remove" | null>(null);
  const [menu, setMenu] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const action = useAction();
  const verification = useAction();
  const { rename, remove, complete } = useSourceWrites(source.workspace_id);
  const path = `${workspacePath(source.workspace_id)}/sources`;
  function close() {
    if (action.pending) return;
    setMode(null);
    requestAnimationFrame(() => trigger.current?.focus());
  }
  return (
    <li className="row flex-wrap sm:flex-nowrap">
      <SourceName source={source} />
      <div className="order-last w-full pl-[50px] sm:order-none sm:w-auto sm:pl-0">
        <SourceStatus source={source} />
        {verification.pending && (
          <output className="meta">Checking uploaded file…</output>
        )}
        {verification.error && <Failure error={verification.error} />}
      </div>
      <fieldset
        className="relative min-w-0"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget))
            setMenu(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && menu) {
            setMenu(false);
            trigger.current?.focus();
          }
        }}
      >
        <legend className="sr-only">Source actions</legend>
        <button
          type="button"
          ref={trigger}
          aria-label={`Actions for ${source.title}`}
          aria-expanded={menu}
          className="icon-button"
          onClick={() => setMenu(!menu)}
        >
          <MoreHorizontal size={20} />
        </button>
        {menu && (
          <div className="panel absolute top-full right-0 z-10 grid min-w-42 p-1 shadow-sm">
            {source.target_status === "pending_upload" && (
              <button
                type="button"
                className="nav-item text-left"
                disabled={verification.pending}
                onClick={() => {
                  setMenu(false);
                  trigger.current?.focus();
                  void verification.run(async (signal) => {
                    await complete(
                      source.source_id,
                      source.target_version,
                      signal,
                    );
                  });
                }}
              >
                Verify uploaded file
              </button>
            )}
            <button
              type="button"
              className="nav-item text-left"
              onClick={() => {
                setMenu(false);
                setMode("rename");
              }}
            >
              Rename
            </button>
            <Link
              className="nav-item"
              href={`${path}/${source.source_id}/replace`}
            >
              Replace content
            </Link>
            <button
              type="button"
              className="nav-item text-left text-danger"
              onClick={() => {
                setMenu(false);
                setMode("remove");
              }}
            >
              Remove source
            </button>
          </div>
        )}
      </fieldset>
      {mode && (
        <Dialog
          title={mode === "remove" ? "Remove source?" : "Rename source"}
          onClose={close}
        >
          <form
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              const title = String(
                new FormData(event.currentTarget).get("title") ?? "",
              ).trim();
              void action.run(async (signal) => {
                if (mode === "remove") await remove(source.source_id, signal);
                else await rename(source.source_id, title, signal);
                if (!signal.aborted) close();
              });
            }}
          >
            {mode === "remove" ? (
              <p className="muted">
                Remove <strong>{source.title}</strong> from this workspace? It
                will no longer be used in future lessons.
              </p>
            ) : (
              <Field
                name={`title-${source.source_id}`}
                label="Source name"
                error={action.error}
              >
                <input
                  {...inputState(`title-${source.source_id}`, action.error)}
                  name="title"
                  defaultValue={source.title}
                  required
                  maxLength={120}
                />
              </Field>
            )}
            {action.error && <Failure error={action.error} />}
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                className="button secondary"
                disabled={action.pending}
                onClick={close}
              >
                Cancel
              </button>
              <button
                type="submit"
                className={`button ${mode === "remove" ? "danger" : ""}`}
                disabled={action.pending}
              >
                {action.pending
                  ? "Saving…"
                  : mode === "remove"
                    ? "Remove source"
                    : "Save name"}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </li>
  );
}

export function Sources({ id }: { id: string }) {
  const workspace = useWorkspace(id);
  const query = useSources(id);
  const entries = query.data?.pages.flatMap((page) => page.items);
  const newUrl = `${workspacePath(id)}/sources/new`;
  if (workspace.isError && !workspace.data)
    return (
      <Failure error={workspace.error} retry={() => void workspace.refetch()} />
    );
  return (
    <div className="page-stack">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1>Sources</h1>
          <p className="muted mt-1">{workspace.data?.title}</p>
        </div>
        <Link href={newUrl} className="button">
          <Plus size={18} />
          Add source
        </Link>
      </header>
      {query.isPending && <output>Loading sources…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {entries?.length === 0 && (
        <div className="panel grid justify-items-center gap-4 p-12 text-center">
          <span className="tile">
            <FileText size={20} />
          </span>
          <h2>No sources yet</h2>
          <p className="muted">
            Add something you want to learn. It will be available for lessons
            once it is searchable.
          </p>
          <Link className="button" href={newUrl}>
            <Plus size={18} />
            Add your first source
          </Link>
        </div>
      )}
      {entries && entries.length > 0 && (
        <ul className="panel">
          {entries.map((source) => (
            <SourceRow key={source.source_id} source={source} />
          ))}
        </ul>
      )}
      {query.hasNextPage && (
        <button
          type="button"
          className="button secondary justify-self-start"
          disabled={query.isFetching}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more sources"}
        </button>
      )}
    </div>
  );
}
