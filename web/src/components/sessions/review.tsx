"use client";

import { FileText, NotebookPen } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Failure } from "@/components/ui";
import { ViewLinks } from "@/components/view-links";
import { useReview, useTranscript, useWorkspaceReports } from "@/hooks/results";
import { formatDuration } from "@/hooks/sessions";
import { useSDK } from "@/providers/services";
import type { Citation, Report } from "@/sdk/results";
import { type Session, sessionPath } from "@/sdk/sessions";

const views = [
  ["summary", "Summary"],
  ["notes", "Notes"],
  ["transcript", "Transcript"],
] as const;

function clock(ms: number) {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function References({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <ul className="grid gap-2 text-sm text-secondary">
      {citations.map((citation, index) => {
        const locations = (citation.locations ?? [citation])
          .map((location) =>
            [
              location.page != null ? `p. ${location.page}` : null,
              location.slide != null ? `Slide ${location.slide}` : null,
              location.section,
              location.timestamp_ms != null
                ? clock(location.timestamp_ms)
                : location.start_seconds != null
                  ? clock(location.start_seconds * 1000)
                  : null,
              location.line_start != null
                ? `Line ${location.line_start}${location.line_end != null && location.line_end !== location.line_start ? `–${location.line_end}` : ""}`
                : null,
            ]
              .filter(Boolean)
              .join(" · "),
          )
          .filter(Boolean);
        return (
          <li
            className="flex items-start gap-2"
            key={`${citation.source_id}-${index}`}
          >
            <FileText className="shrink-0" size={16} aria-hidden="true" />
            <span>
              {citation.title ?? `Source ${citation.source_id}`} · v
              {citation.version}
              {locations.length > 0 && ` · ${locations.join("; ")}`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Topics({
  title,
  items,
  highlight = false,
}: {
  title: string;
  items: string[];
  highlight?: boolean;
}) {
  if (!items.length) return null;
  return (
    <section
      className={
        highlight ? "grid gap-3 rounded-xl bg-selected p-5" : "grid gap-3"
      }
    >
      <h2 className={highlight ? "eyebrow" : undefined}>{title}</h2>
      <ul
        className={
          highlight
            ? "grid gap-2 font-reading text-xl text-board"
            : "grid list-disc gap-2 pl-5"
        }
      >
        {[...new Set(items)].map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function ReportReader({ report, notes }: { report: Report; notes: boolean }) {
  return (
    <article className="grid gap-7 [overflow-wrap:anywhere]">
      {notes ? (
        <>
          <h2>Lesson notes</h2>
          {report.detailed_notes_md ? (
            <div className="lesson-markdown">
              <Markdown
                skipHtml
                remarkPlugins={[remarkGfm]}
                components={{
                  img: ({ alt }) => alt ?? "",
                  a: ({ children }) => <span>{children}</span>,
                }}
              >
                {report.detailed_notes_md}
              </Markdown>
            </div>
          ) : (
            <p className="muted">No detailed notes were generated.</p>
          )}
        </>
      ) : (
        <>
          <section className="grid gap-3">
            <h2>What you covered</h2>
            <p className="font-reading text-lg leading-relaxed">
              {report.summary}
            </p>
          </section>
          <Topics title="Key points" items={report.key_points} />
          <Topics title="Revision topics" items={report.revision_topics} />
          <Topics title="Next topics" items={report.next_topics} />
        </>
      )}
      <Topics
        title="Questions to revisit"
        items={report.unresolved_questions}
        highlight
      />
      {report.source_references.length > 0 && (
        <section className="grid gap-3">
          <h2>Source references</h2>
          <References citations={report.source_references} />
        </section>
      )}
    </article>
  );
}

function Transcript({ workspace, id }: { workspace: string; id: string }) {
  const query = useTranscript(workspace, id);
  const turns = query.data?.pages.flatMap((page) => page.items);
  const { results } = useSDK();
  const controller = useRef<AbortController | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<unknown>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function exportTranscript() {
    if (controller.current) return;
    const work = new AbortController();
    controller.current = work;
    setExporting(true);
    setExportError(null);
    try {
      const transcript = await results.exportTranscript(id, work.signal);
      work.signal.throwIfAborted();
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(transcript, null, 2)], {
          type: "application/json",
        }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = `transcript-${id}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      if (!work.signal.aborted) setExportError(error);
    } finally {
      if (controller.current === work) {
        controller.current = null;
        if (!work.signal.aborted) setExporting(false);
      }
    }
  }
  return (
    <section className="grid gap-4" aria-labelledby="transcript-title">
      <h2 id="transcript-title" className="sr-only">
        Conversation transcript
      </h2>
      {query.isPending && <output>Loading transcript…</output>}
      {turns?.length === 0 && (
        <p className="muted">No confirmed dialogue was recorded.</p>
      )}
      {turns && turns.length > 0 && (
        <button
          className="button secondary justify-self-start"
          type="button"
          disabled={exporting}
          onClick={() => void exportTranscript()}
        >
          {exporting ? "Exporting…" : "Download transcript"}
        </button>
      )}
      {exportError != null && (
        <Failure error={exportError} retry={() => void exportTranscript()} />
      )}
      {turns && turns.length > 0 && (
        <ol className="grid gap-6">
          {turns.map((turn) => (
            <li
              key={turn.sequence_no}
              className="grid gap-2 [overflow-wrap:anywhere]"
            >
              <p className="meta">
                <strong className="text-accent">
                  {turn.speaker === "user" ? "You" : "Tutor"}
                </strong>
                {" · "}
                {clock(turn.start_ms)}
                {turn.interrupted && " · Interrupted"}
              </p>
              <p className="whitespace-pre-wrap font-reading leading-relaxed">
                {turn.content}
              </p>
              <References citations={turn.citations} />
            </li>
          ))}
        </ol>
      )}
      {query.error && (
        <Failure
          error={query.error}
          retry={() =>
            void (query.isFetchNextPageError
              ? query.fetchNextPage()
              : query.refetch())
          }
        />
      )}
      {query.hasNextPage && !query.isFetchNextPageError && (
        <button
          className="button secondary justify-self-start"
          type="button"
          disabled={query.isFetching}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more turns"}
        </button>
      )}
    </section>
  );
}

export function SessionReview({
  entry,
  status,
  date,
}: {
  entry: Session;
  status: string;
  date: string;
}) {
  const { workspace_id: workspace, session_id: id } = entry;
  const requested = useSearchParams().get("view");
  const view =
    requested === "notes" || requested === "transcript" ? requested : "summary";
  const { progress, report } = useReview(workspace, id, view !== "transcript");
  const artifact = report.data?.artifact;
  return (
    <>
      <header>
        <h1 className="[overflow-wrap:anywhere]">
          {entry.title ?? artifact?.title ?? "Untitled session"}
        </h1>
        <p className="muted mt-1">{date}</p>
      </header>
      <div className="meta -mt-3 flex flex-wrap items-baseline gap-x-2">
        <h2 className="text-sm font-sans">{status}</h2>
        {entry.duration_seconds != null && (
          <p>· Connected time: {formatDuration(entry.duration_seconds)}</p>
        )}
      </div>
      <ViewLinks
        label="Session review"
        path={sessionPath(workspace, id)}
        views={views}
        current={view}
      />
      {progress.data?.status === "partial" && (
        <p className="meta">
          Some post-call processing did not complete. Available results are
          shown below.
        </p>
      )}
      {view === "transcript" ? (
        <Transcript key={id} workspace={workspace} id={id} />
      ) : (
        <>
          {artifact && (
            <ReportReader report={artifact} notes={view === "notes"} />
          )}
          {report.error && (
            <Failure error={report.error} retry={() => void report.refetch()} />
          )}
          {!artifact && !report.error && (
            <output className="panel muted p-5">
              {progress.data?.status === "not_applicable"
                ? "No report is available for this session."
                : report.data?.status === "failed"
                  ? "The lesson report could not be generated. You can still check the transcript."
                  : report.isPending
                    ? "Loading report…"
                    : "Your lesson report is being prepared. Check the transcript in the meantime."}
            </output>
          )}
          {!artifact && progress.error && report.data?.status === "pending" && (
            <Failure
              error={progress.error}
              retry={() => void progress.refetch()}
            />
          )}
        </>
      )}
    </>
  );
}

export function WorkspaceReports({ workspace }: { workspace: string }) {
  const query = useWorkspaceReports(workspace);
  const reports = query.data?.pages.flatMap((page) => page.items);
  return (
    <div className="page-stack">
      <header>
        <h1>Notes</h1>
        <p className="muted mt-1">Study reports from your sessions.</p>
      </header>
      {query.isPending && <output>Loading notes…</output>}
      {reports?.length === 0 && (
        <p className="panel muted p-5">
          Published lesson notes will appear here.
        </p>
      )}
      {reports && reports.length > 0 && (
        <ul className="grid gap-4">
          {reports.map((report) => (
            <li className="panel" key={report.session_id}>
              <Link
                className="grid gap-2 rounded-panel p-5 hover:bg-selected [overflow-wrap:anywhere]"
                href={`${sessionPath(workspace, report.session_id)}?view=notes`}
              >
                <NotebookPen
                  size={18}
                  className="text-accent"
                  aria-hidden="true"
                />
                <span className="font-reading text-xl font-semibold text-board">
                  {report.title ?? "Untitled session"}
                </span>
                {report.description && (
                  <span className="meta">{report.description}</span>
                )}
                <span className="text-link text-sm">
                  Read notes <span aria-hidden="true">→</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {query.error && (
        <Failure
          error={query.error}
          retry={() =>
            void (query.isFetchNextPageError
              ? query.fetchNextPage()
              : query.refetch())
          }
        />
      )}
      {query.hasNextPage && !query.isFetchNextPageError && (
        <button
          className="button secondary justify-self-start"
          type="button"
          disabled={query.isFetching}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more reports"}
        </button>
      )}
    </div>
  );
}
