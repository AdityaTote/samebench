"use client";

import { ClipboardPaste, FileUp, Link2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction, useIntent } from "@/hooks/actions";
import { useSource, useSourceWrites } from "@/hooks/sources";
import { useWorkspace } from "@/hooks/workspaces";
import { DeskError } from "@/sdk/http";
import type { Source, SourceText, UploadProgress } from "@/sdk/sources";
import { fileMetadata } from "@/sdk/storage";
import { workspacePath } from "@/sdk/workspaces";

const modes = [
  { key: "upload", title: "File", icon: FileUp },
  { key: "url", title: "Link", icon: Link2 },
  { key: "paste", title: "Paste text", icon: ClipboardPaste },
] as const;
const linksEnabled = process.env.NEXT_PUBLIC_SOURCE_LINKS === "true";
const youtubeEnabled = process.env.NEXT_PUBLIC_SOURCE_YOUTUBE === "true";
const uploadMimes = new Map([
  ["txt", "text/plain"],
  ["md", "text/markdown"],
  ["markdown", "text/markdown"],
  ["pdf", "application/pdf"],
  ["doc", "application/msword"],
  [
    "docx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ],
  ["ppt", "application/vnd.ms-powerpoint"],
  [
    "pptx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ],
  ["png", "image/png"],
  ["jpg", "image/jpeg"],
  ["jpeg", "image/jpeg"],
  ["webp", "image/webp"],
  ["mp3", "audio/mpeg"],
  ["wav", "audio/wav"],
  ["m4a", "audio/mp4"],
  ["mp4", "video/mp4"],
  ["webm", "video/webm"],
  ["vtt", "text/vtt"],
  ["srt", "application/x-subrip"],
]);
const uploadAccept = Array.from(uploadMimes.keys(), (ext) => `.${ext}`).join(
  ",",
);

export function ReplaceSource({
  workspace,
  id,
}: {
  workspace: string;
  id: string;
}) {
  const source = useSource(workspace, id);
  if (source.data)
    return <SourceForm workspace={workspace} source={source.data} />;
  return source.error ? (
    <Failure error={source.error} retry={() => void source.refetch()} />
  ) : (
    <output>Loading source…</output>
  );
}

export function SourceForm({
  workspace,
  source,
}: {
  workspace: string;
  source?: Source;
}) {
  const router = useRouter();
  const info = useWorkspace(workspace);
  const action = useAction();
  const writes = useSourceWrites(workspace);
  const intent = useIntent();
  const uploadKey = useRef<string | undefined>(undefined);
  const [mode, setMode] = useState<Source["input_kind"]>(
    source?.input_kind === "url" && !linksEnabled
      ? "paste"
      : (source?.input_kind ?? "upload"),
  );
  const [file, setFile] = useState<File | null>(null);
  const [drafts, setDrafts] = useState({
    url: "",
    text: "",
    urlTitle: "",
    pasteTitle: "",
  });
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [cancelled, setCancelled] = useState(false);
  const path = `${workspacePath(workspace)}/sources`;

  if (info.error && !info.data)
    return <Failure error={info.error} retry={() => void info.refetch()} />;
  return (
    <div className="page-stack">
      <header>
        <h1>{source ? "Replace source content" : "Add source"}</h1>
        <p className="muted mt-1">{source?.title ?? info.data?.title}</p>
      </header>
      {source?.is_searchable && (
        <p className="muted max-w-[688px]">
          Version {source.active_version} stays searchable while the new version
          is prepared.
        </p>
      )}
      <fieldset className="flex max-w-[688px] flex-wrap gap-2">
        <legend className="sr-only">Source type</legend>
        {modes.map(({ key, title, icon: Icon }) => (
          <button
            type="button"
            key={key}
            aria-pressed={mode === key}
            disabled={action.pending}
            className={`button ${mode === key ? "" : "secondary"}`}
            onClick={() => setMode(key)}
          >
            <Icon size={18} />
            {title}
          </button>
        ))}
      </fieldset>
      <form
        className="form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          setCancelled(false);
          void action.run(async (signal) => {
            try {
              if (mode === "upload") {
                const ext = file?.name.split(".").at(-1)?.toLowerCase();
                const mime = ext ? uploadMimes.get(ext) : undefined;
                if (
                  !file ||
                  !file.size ||
                  !mime ||
                  file.size > 50 * 1024 ** 2
                ) {
                  throw new DeskError(
                    "Choose a supported, non-empty file up to 50 MB.",
                    "INVALID_FILE",
                    422,
                    {
                      file: "Choose a supported document, image, media or text file.",
                    },
                  );
                }
                const metadata = await fileMetadata(file, mime);
                if (signal.aborted) return;
                const key = intent.keyFor(JSON.stringify(metadata), mode);
                const priorAttempt = key === uploadKey.current;
                uploadKey.current = key;
                await writes.upload({
                  id: source?.source_id,
                  file,
                  metadata,
                  intent: key,
                  signal,
                  priorAttempt,
                  onProgress: setProgress,
                });
              } else {
                const title =
                  (mode === "paste"
                    ? drafts.pasteTitle
                    : drafts.urlTitle
                  ).trim() || undefined;
                let input: SourceText;
                if (mode === "paste") {
                  if (
                    !drafts.text.trim() ||
                    [...drafts.text].length > 100_000
                  ) {
                    throw new DeskError(
                      "Enter up to 100,000 characters of source text.",
                      "INVALID_TEXT",
                      422,
                      { text: "Enter non-empty text within the limit." },
                    );
                  }
                  input = { input_kind: "paste", text: drafts.text, title };
                } else {
                  const url = URL.parse(drafts.url.trim());
                  if (
                    !linksEnabled ||
                    !url ||
                    !["http:", "https:"].includes(url.protocol) ||
                    url.username ||
                    url.password
                  ) {
                    throw new DeskError(
                      "Enter a public HTTP or HTTPS link.",
                      "INVALID_URL",
                      422,
                      { url: "Check the address." },
                    );
                  }
                  if (
                    !youtubeEnabled &&
                    /(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$/i.test(
                      url.hostname,
                    )
                  ) {
                    throw new DeskError(
                      "YouTube captions are not configured for this deployment.",
                      "YOUTUBE_UNAVAILABLE",
                    );
                  }
                  input = { input_kind: "url", url: drafts.url.trim(), title };
                }
                // Keep a separate intent per source mode; moving between modes preserves drafts.
                await writes.add(
                  source?.source_id,
                  input,
                  intent.keyFor(JSON.stringify(input), mode),
                  signal,
                );
              }
              if (!signal.aborted) {
                intent.clear();
                uploadKey.current = undefined;
                form.reset();
                setFile(null);
                setDrafts({ url: "", text: "", urlTitle: "", pasteTitle: "" });
                setMode(
                  source?.input_kind === "url" && !linksEnabled
                    ? "paste"
                    : (source?.input_kind ?? "upload"),
                );
                router.push(path);
              }
            } finally {
              if (!signal.aborted) setProgress(null);
            }
          });
        }}
      >
        {mode === "upload" && (
          <div className="panel border-dashed p-5 sm:p-8">
            <Field
              name="file"
              label="Choose a file"
              hint="PDF, Word, PowerPoint, images, audio, video, captions or text · up to 50 MB"
              error={action.error}
            >
              <input
                {...inputState("file", action.error, true)}
                type="file"
                accept={uploadAccept}
                disabled={action.pending}
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </Field>
            {file && <p className="meta mt-3">{file.name}</p>}
            {file && /\.pptx?$/i.test(file.name) && (
              <output className="meta mt-3 block">
                Samebench reads slide text and can recognize words in images.
                Describe diagrams and chart relationships in the speaker notes.
                Unsupported visuals can prevent the deck from becoming
                searchable.
              </output>
            )}
          </div>
        )}
        {mode === "url" && !linksEnabled && (
          <p className="panel muted p-5">
            Link ingestion is unavailable on this deployment. Upload a file or
            paste the text instead.
          </p>
        )}
        {mode === "url" && linksEnabled && (
          <Field name="url" label="Public link" error={action.error}>
            <input
              {...inputState("url", action.error)}
              type="url"
              required
              value={drafts.url}
              disabled={action.pending}
              onChange={(event) =>
                setDrafts({ ...drafts, url: event.target.value })
              }
            />
          </Field>
        )}
        {(mode === "paste" || (mode === "url" && linksEnabled)) && !source && (
          <Field
            name="title"
            label="Source title (optional)"
            error={action.error}
          >
            <input
              {...inputState("title", action.error)}
              maxLength={240}
              disabled={action.pending}
              value={mode === "paste" ? drafts.pasteTitle : drafts.urlTitle}
              onChange={(event) =>
                setDrafts({
                  ...drafts,
                  [mode === "paste" ? "pasteTitle" : "urlTitle"]:
                    event.target.value,
                })
              }
            />
          </Field>
        )}
        {mode === "paste" && (
          <Field name="text" label="Source text" error={action.error}>
            <textarea
              {...inputState("text", action.error)}
              rows={9}
              required
              value={drafts.text}
              disabled={action.pending}
              onChange={(event) =>
                setDrafts({ ...drafts, text: event.target.value })
              }
            />
          </Field>
        )}
        {progress && (
          <div className="grid gap-2">
            <output>
              {progress.stage === "reserving"
                ? "Preparing upload…"
                : progress.stage === "confirming"
                  ? "Verifying uploaded file…"
                  : "Transferring file…"}
            </output>
            {progress.stage === "transferring" && (
              <progress
                className="w-full accent-board"
                aria-label="Upload progress"
                value={progress.percent}
                max={100}
              />
            )}
          </div>
        )}
        {cancelled && (
          <output className="muted">
            Stopped waiting. Retry here to check the same upload, or view the
            source list.
          </output>
        )}
        {action.error && <Failure error={action.error} />}
        <div className="flex flex-wrap gap-3">
          <button
            type="submit"
            className="button"
            disabled={
              action.pending || !info.data || (mode === "url" && !linksEnabled)
            }
            aria-busy={action.pending}
          >
            <Upload size={18} />
            {action.pending
              ? "Submitting…"
              : source
                ? "Submit replacement"
                : mode === "upload"
                  ? "Upload file"
                  : "Add source"}
          </button>
          {action.pending ? (
            <button
              type="button"
              className="button secondary"
              onClick={() => {
                action.cancel();
                setProgress(null);
                setCancelled(true);
              }}
            >
              Cancel transfer
            </button>
          ) : (
            <Link className="button quiet" href={path}>
              Cancel
            </Link>
          )}
        </div>
        <p className="meta">
          Sources are searchable after processing finishes.
        </p>
      </form>
    </div>
  );
}
