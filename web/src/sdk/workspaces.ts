import { z } from "zod";
import type { DeskTransport } from "./http";

export function page<T>(item: z.ZodType<T>) {
  return z.object({ items: z.array(item), next_cursor: z.string().nullable() });
}

const workspace = z.object({
  workspace_id: z.uuid(),
  title: z.string(),
  learning_objective: z.string().nullable(),
  custom_instructions: z.string().nullable(),
  created_at: z.iso.datetime({ offset: true }),
  updated_at: z.iso.datetime({ offset: true }),
});
const workspacePage = page(workspace);
export type Workspace = z.infer<typeof workspace>;
export type WorkspaceInput = Pick<
  Workspace,
  "learning_objective" | "custom_instructions"
> & { title?: string };

export function workspacePath(id: string) {
  return `/workspaces/${encodeURIComponent(id)}`;
}

export class WorkspaceService {
  constructor(private readonly desk: DeskTransport) {}
  list(cursor: string | null, signal: AbortSignal) {
    return this.desk.request("GET", "/api/v1/workspaces", workspacePage, {
      cursor,
      signal,
    });
  }
  get(id: string, signal: AbortSignal) {
    return this.desk.request("GET", `/api/v1${workspacePath(id)}`, workspace, {
      signal,
    });
  }
  create(data: WorkspaceInput, intent: string, signal: AbortSignal) {
    return this.desk.request("POST", "/api/v1/workspaces", workspace, {
      data,
      intent,
      signal,
    });
  }
  update(id: string, data: WorkspaceInput, signal: AbortSignal) {
    return this.desk.request(
      "PATCH",
      `/api/v1${workspacePath(id)}`,
      workspace,
      { data, signal },
    );
  }
  remove(id: string, signal: AbortSignal) {
    return this.desk.request(
      "DELETE",
      `/api/v1${workspacePath(id)}`,
      z.null(),
      { signal },
    );
  }
}
