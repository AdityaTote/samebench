import { z } from "zod";
import { DeskError, type DeskTransport } from "./http";
import { page, workspacePath } from "./workspaces";

const status = z.enum([
  "created",
  "connecting",
  "active",
  "reconnecting",
  "ended",
  "failed",
]);
const date = z.iso.datetime({ offset: true });
const seconds = z.number().int().nonnegative();
const session = z.object({
  session_id: z.uuid(),
  workspace_id: z.uuid(),
  status,
  title: z.string().nullable(),
  created_at: date,
  started_at: date.nullable(),
  ended_at: date.nullable(),
  reconnect_until: date.nullable(),
  duration_seconds: seconds.nullable(),
  budget_seconds: seconds.nullable(),
  end_reason: z.string().nullable(),
});
const sessionPage = page(session);
const grant = z.object({
  session_id: z.uuid(),
  workspace_id: z.uuid(),
  status,
  budget_seconds: seconds,
  voice: z.object({
    signaling_url: z.url(),
    join_token: z.string().min(1),
    expires_in: z.number().positive(),
  }),
});
const usage = z.object({
  plan_code: z.string(),
  plan_name: z.string(),
  access_mode: z.string(),
  voice_limit_seconds: seconds,
  voice_used_seconds: seconds,
  active_duration_seconds: seconds,
  remaining_seconds: seconds,
  active_session_id: z.uuid().nullable(),
  expires_at: date.nullable(),
});
const usageEvents = page(
  z.object({
    workspace_id: z.uuid().nullable(),
    session_id: z.uuid().nullable(),
    usage_type: z.literal("voice_duration"),
    quantity: z.number().nonnegative(),
    unit: z.literal("seconds"),
    occurred_at: date,
  }),
);

export type Session = z.infer<typeof session>;
export type Grant = z.infer<typeof grant>;
export function terminal(status: Session["status"]) {
  return status === "ended" || status === "failed";
}
export function sessionPath(workspace: string, session: string) {
  return `${workspacePath(workspace)}/sessions/${encodeURIComponent(session)}`;
}
const root = (id: string) => `/api/v1${workspacePath(id)}/sessions`;
export const sessionResource = (id: string) =>
  `/api/v1/sessions/${encodeURIComponent(id)}`;

export class SessionService {
  constructor(private readonly desk: DeskTransport) {}
  list(id: string, cursor: string | null, signal: AbortSignal) {
    return this.desk.request("GET", root(id), sessionPage, { cursor, signal });
  }
  async get(workspace: string, id: string, signal: AbortSignal) {
    const result = await this.getOwned(id, signal);
    if (result.workspace_id !== workspace)
      throw new DeskError(
        "Session not found in this workspace.",
        "NOT_FOUND",
        404,
      );
    return result;
  }
  getOwned(id: string, signal: AbortSignal) {
    return this.desk.request("GET", sessionResource(id), session, { signal });
  }
  async join(
    workspace: string,
    instruction: string,
    intent: string,
    signal: AbortSignal,
  ) {
    const result = await this.desk.request("POST", root(workspace), grant, {
      data: instruction ? { initial_instruction: instruction } : {},
      intent,
      signal,
    });
    if (result.workspace_id !== workspace)
      throw new DeskError(
        "Desk returned the wrong session.",
        "INVALID_RESPONSE",
      );
    return result;
  }
  async renew(workspace: string, id: string, signal: AbortSignal) {
    const result = await this.desk.request(
      "POST",
      `${sessionResource(id)}/join-token`,
      grant,
      { signal },
    );
    if (result.workspace_id !== workspace || result.session_id !== id)
      throw new DeskError(
        "Desk returned the wrong session.",
        "INVALID_RESPONSE",
      );
    return result;
  }
  usage(signal: AbortSignal) {
    return this.desk.request("GET", "/api/v1/profile/usage", usage, { signal });
  }
  usageEvents(cursor: string | null, signal: AbortSignal) {
    return this.desk.request(
      "GET",
      "/api/v1/profile/usage/events",
      usageEvents,
      {
        cursor,
        signal,
      },
    );
  }
}
