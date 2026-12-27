"use client";

import { AudioLines, ChevronLeft, Mic, MicOff } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction, useIntent } from "@/hooks/actions";
import { useMicrophone } from "@/hooks/microphone";
import { formatDuration, useSessionActions, useUsage } from "@/hooks/sessions";
import { useSources } from "@/hooks/sources";
import { useWorkspace } from "@/hooks/workspaces";
import { useCall } from "@/providers/call";
import { DeskError } from "@/sdk/http";
import { sessionPath, terminal } from "@/sdk/sessions";
import { workspacePath } from "@/sdk/workspaces";

type Microphone = ReturnType<typeof useMicrophone>;

export function MicCheck({
  microphone,
  disabled,
}: {
  microphone: Microphone;
  disabled?: boolean;
}) {
  const { mic, check } = microphone;
  const Icon = mic.state === "blocked" ? MicOff : Mic;
  return (
    <section className="grid gap-3">
      <h2>Microphone</h2>
      <div className="panel flex flex-wrap items-center gap-3 p-4">
        <span className="tile">
          <Icon size={20} />
        </span>
        <div className="min-w-0 grow">
          <strong className="block text-board">
            {mic.state === "ready"
              ? mic.label
              : mic.state === "blocked"
                ? "Microphone blocked or unavailable"
                : "Check your microphone"}
          </strong>
          <output className="meta block">
            {mic.state === "ready"
              ? "Ready to join"
              : mic.state === "blocked"
                ? mic.message
                : mic.state === "checking"
                  ? "Waiting for microphone permission…"
                  : "Allow access before starting your session."}
          </output>
        </div>
        {mic.state !== "ready" && (
          <button
            type="button"
            className="button secondary"
            disabled={disabled || mic.state === "checking"}
            onClick={() => void check()}
          >
            {mic.state === "blocked"
              ? "Try microphone again"
              : "Check microphone"}
          </button>
        )}
      </div>
    </section>
  );
}

export function Setup({ workspace }: { workspace: string }) {
  const router = useRouter();
  const path = workspacePath(workspace);
  const info = useWorkspace(workspace);
  const catalog = useSources(workspace);
  const usage = useUsage();
  const sessions = useSessionActions();
  const { call } = useCall();
  const microphone = useMicrophone();
  const action = useAction();
  const intent = useIntent();
  const searchable =
    catalog.data?.pages
      .flatMap((page) => page.items)
      .filter((source) => source.is_searchable).length ?? 0;
  const expired = Boolean(
    usage.data?.expires_at && Date.parse(usage.data.expires_at) <= Date.now(),
  );
  const outOfTime = usage.data?.remaining_seconds === 0;
  const active = usage.data?.active_session_id;
  const voiceAvailable = sessions.voiceEnabled;
  const ready =
    voiceAvailable &&
    Boolean(info.data && usage.data) &&
    searchable > 0 &&
    !expired &&
    !outOfTime &&
    !active &&
    microphone.mic.state === "ready" &&
    call.available();

  return (
    <div className="page-stack">
      <header>
        <Link
          href={path}
          className="meta mb-3 inline-flex items-center gap-1.5 font-semibold lg:hidden"
        >
          <ChevronLeft size={16} />
          {info.data?.title ?? "Workspace"}
        </Link>
        <h1>Session setup</h1>
      </header>
      {info.error && (
        <Failure error={info.error} retry={() => void info.refetch()} />
      )}
      <form
        className="form-stack gap-7"
        onSubmit={(event) => {
          event.preventDefault();
          if (!ready || !microphone.current()) return;
          const form = event.currentTarget;
          const instruction = String(
            new FormData(form).get("initial_instruction") ?? "",
          ).trim();
          const key = intent.keyFor(instruction);
          void action.run(async (signal) => {
            try {
              const grant = await sessions.join(
                workspace,
                instruction,
                key,
                signal,
              );
              signal.throwIfAborted();
              intent.clear();
              form.reset();
              const stream = microphone.take();
              if (!stream) {
                router.push(sessionPath(workspace, grant.session_id));
                return;
              }
              try {
                call.start(workspace, grant.session_id, stream, grant);
              } catch (error) {
                for (const track of stream.getTracks()) track.stop();
                throw error;
              }
              router.push(`${sessionPath(workspace, grant.session_id)}/live`);
            } catch (error) {
              if (
                error instanceof DeskError &&
                error.code === "SESSION_ALREADY_STARTED" &&
                error.sessionId
              ) {
                const current = await sessions.get(
                  workspace,
                  error.sessionId,
                  signal,
                );
                if (!signal.aborted) {
                  intent.clear();
                  form.reset();
                  router.push(
                    terminal(current.status)
                      ? sessionPath(workspace, current.session_id)
                      : `${sessionPath(workspace, current.session_id)}/live`,
                  );
                }
                return;
              }
              if (
                error instanceof DeskError &&
                [
                  "NO_READY_SOURCE",
                  "CALL_IN_PROGRESS",
                  "VOICE_LIMIT_REACHED",
                  "PLAN_EXPIRED",
                ].includes(error.code)
              ) {
                void usage.refetch();
                void catalog.refetch();
              }
              throw error;
            }
          });
        }}
      >
        <Field
          name="initial_instruction"
          label="What would you like to cover?"
          error={action.error}
        >
          <textarea
            {...inputState("initial_instruction", action.error)}
            rows={3}
            maxLength={4000}
            placeholder="Add an optional instruction for your Tutor."
            disabled={action.pending}
          />
        </Field>
        {voiceAvailable && (
          <MicCheck microphone={microphone} disabled={action.pending} />
        )}
        {!voiceAvailable && (
          <p className="panel muted p-4">
            Voice is unavailable on this deployment.
          </p>
        )}
        <div className="grid gap-2">
          {catalog.isPending || usage.isPending ? (
            <output>Checking session availability…</output>
          ) : null}
          {catalog.error && (
            <Failure
              error={catalog.error}
              retry={() => void catalog.refetch()}
            />
          )}
          {usage.error && (
            <Failure error={usage.error} retry={() => void usage.refetch()} />
          )}
          {catalog.data && (
            <p className="muted">
              {searchable
                ? `${searchable} ${searchable === 1 ? "source" : "sources"} ready${catalog.hasNextPage ? " on loaded pages" : ""}`
                : "No searchable sources on loaded pages"}
              {usage.data
                ? ` · ${formatDuration(usage.data.remaining_seconds)} left`
                : ""}
            </p>
          )}
          {!searchable && catalog.hasNextPage && (
            <button
              type="button"
              className="button secondary justify-self-start"
              disabled={catalog.isFetching}
              onClick={() => void catalog.fetchNextPage()}
            >
              Check more sources
            </button>
          )}
          {!searchable && catalog.data && !catalog.hasNextPage && (
            <Link className="text-link" href={`${path}/sources`}>
              View workspace sources
            </Link>
          )}
          {expired && <p className="error">Your assigned plan has expired.</p>}
          {outOfTime && (
            <p className="error">Your voice allowance has been used.</p>
          )}
          {active && <OpenSession id={active} />}
        </div>
        {action.error && <Failure error={action.error} />}
        <button
          type="submit"
          className="button lesson w-full"
          disabled={!ready || action.pending}
          aria-busy={action.pending}
        >
          <AudioLines size={19} />
          {action.pending ? "Requesting admission…" : "Join session"}
        </button>
      </form>
    </div>
  );
}

function OpenSession({ id }: { id: string }) {
  const { getOwned } = useSessionActions();
  const router = useRouter();
  const action = useAction();
  return (
    <div className="grid justify-items-start gap-2">
      <p className="error">There is already an open session on your account.</p>
      <button
        type="button"
        className="button secondary"
        disabled={action.pending}
        onClick={() =>
          void action.run(async (signal) => {
            const session = await getOwned(id, signal);
            if (!signal.aborted)
              router.push(
                sessionPath(session.workspace_id, session.session_id),
              );
          })
        }
      >
        Open current session
      </button>
      {action.error && <Failure error={action.error} />}
    </div>
  );
}
