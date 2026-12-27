"use client";

import { Check, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Dialog } from "@/components/confirm-dialog";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction, useIntent } from "@/hooks/actions";
import { useWorkspace, useWorkspaceWrites } from "@/hooks/workspaces";
import { type Workspace, workspacePath } from "@/sdk/workspaces";

export function EditWorkspace({ id }: { id: string }) {
  const query = useWorkspace(id);
  if (query.data) return <WorkspaceForm key={id} workspace={query.data} />;
  return query.error ? (
    <Failure error={query.error} retry={() => void query.refetch()} />
  ) : (
    <output>Loading workspace…</output>
  );
}

export function WorkspaceForm({ workspace }: { workspace?: Workspace }) {
  const router = useRouter();
  const { create, update, remove } = useWorkspaceWrites();
  const action = useAction();
  const deletion = useAction();
  const intent = useIntent();
  const [confirming, setConfirming] = useState(false);
  const back = workspace ? workspacePath(workspace.workspace_id) : "/";
  return (
    <div className="page-stack">
      <h1>{workspace ? "Edit workspace" : "New workspace"}</h1>
      <form
        className="form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          const formElement = event.currentTarget;
          const form = new FormData(formElement);
          const text = (name: string) => String(form.get(name) ?? "").trim();
          const input = {
            title: text("title") || undefined,
            learning_objective: text("learning_objective") || null,
            custom_instructions: text("custom_instructions") || null,
          };
          const key = intent.keyFor(JSON.stringify(input));
          void action.run(async (signal) => {
            const saved = workspace
              ? await update(workspace.workspace_id, input, signal)
              : await create(input, key, signal);
            if (!signal.aborted) {
              intent.clear();
              if (!workspace) formElement.reset();
              router.push(workspacePath(saved.workspace_id));
            }
          });
        }}
      >
        <Field name="title" label="Workspace name" error={action.error}>
          <input
            {...inputState("title", action.error)}
            maxLength={120}
            placeholder="Untitled workspace"
            defaultValue={workspace?.title}
            required={Boolean(workspace)}
          />
        </Field>
        <Field
          name="learning_objective"
          label="Learning objective"
          error={action.error}
        >
          <textarea
            {...inputState("learning_objective", action.error)}
            maxLength={2000}
            rows={3}
            defaultValue={workspace?.learning_objective ?? ""}
          />
        </Field>
        <Field
          name="custom_instructions"
          label="Tutor instructions"
          error={action.error}
        >
          <textarea
            {...inputState("custom_instructions", action.error)}
            maxLength={4000}
            rows={4}
            defaultValue={workspace?.custom_instructions ?? ""}
          />
        </Field>
        {action.error && <Failure error={action.error} />}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="submit"
            className="button"
            disabled={action.pending}
            aria-busy={action.pending}
          >
            {workspace ? <Check size={18} /> : <Plus size={18} />}
            {action.pending
              ? "Saving…"
              : workspace
                ? "Save changes"
                : "Create workspace"}
          </button>
          <Link className="button quiet" href={back}>
            Cancel
          </Link>
        </div>
      </form>
      {workspace && (
        <section className="max-w-[688px] border-t border-rule pt-5">
          <h2>Remove workspace</h2>
          <p className="muted my-3">
            Remove this workspace and its sources and sessions from your bench.
          </p>
          <button
            type="button"
            className="button secondary text-danger"
            disabled={action.pending}
            onClick={() => setConfirming(true)}
          >
            Remove workspace
          </button>
          {confirming && (
            <Dialog
              title="Remove workspace?"
              onClose={() => {
                if (!deletion.pending) setConfirming(false);
              }}
            >
              <p className="muted">
                Remove <strong>{workspace.title}</strong> and its sources and
                sessions? This cannot be undone here.
              </p>
              {deletion.error && <Failure error={deletion.error} />}
              <div className="mt-5 flex flex-wrap gap-3">
                <button
                  type="button"
                  className="button secondary"
                  disabled={deletion.pending}
                  onClick={() => setConfirming(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="button danger"
                  disabled={deletion.pending}
                  onClick={() =>
                    void deletion.run(async (signal) => {
                      await remove(workspace.workspace_id, signal);
                      if (!signal.aborted) router.replace("/");
                    })
                  }
                >
                  {deletion.pending ? "Removing…" : "Remove workspace"}
                </button>
              </div>
            </Dialog>
          )}
        </section>
      )}
    </div>
  );
}
