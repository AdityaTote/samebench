import { z } from "zod";
import { DeskError, type DeskTransport } from "./http";
import {
  type fileMetadata,
  type StorageTransport,
  signedUpload,
} from "./storage";
import { page, workspacePath } from "./workspaces";

const statuses = z.enum([
  "pending_upload",
  "queued",
  "processing",
  "ready",
  "failed",
  "cancelled",
  "retired",
]);
const source = z.object({
  workspace_id: z.uuid(),
  source_id: z.uuid(),
  title: z.string(),
  input_kind: z.enum(["upload", "url", "paste"]),
  content_type: z.string().nullable(),
  target_version: z.number().int().positive(),
  target_status: statuses,
  active_version: z.number().int().positive().nullable(),
  is_searchable: z.boolean(),
  latest_is_searchable: z.boolean(),
  stage: z.string().nullable(),
  job_status: z.string().nullable(),
  error_code: z.string().nullable(),
});
const sourcePage = page(source);
const accepted = z.object({
  source_id: z.uuid(),
  version: z.number().int().positive(),
  job_id: z.uuid(),
  target_status: statuses,
});
const reservation = z.object({
  source_id: z.uuid(),
  version: z.number().int().positive(),
  target_status: statuses,
  upload: signedUpload,
});
const root = (id: string) => `/api/v1${workspacePath(id)}/sources`;
const resource = (id: string) => `/api/v1/sources/${encodeURIComponent(id)}`;

export type Source = z.infer<typeof source>;
export type SourceText =
  | { input_kind: "paste"; title?: string; text: string }
  | { input_kind: "url"; title?: string; url: string };
export type UploadProgress =
  | { stage: "reserving" | "confirming" }
  | { stage: "transferring"; percent: number };

export class SourceService {
  constructor(
    private readonly desk: DeskTransport,
    private readonly storage: StorageTransport,
  ) {}

  list(id: string, cursor: string | null, signal: AbortSignal) {
    return this.desk.request("GET", root(id), sourcePage, { cursor, signal });
  }
  async get(workspace: string, id: string, signal: AbortSignal) {
    const result = await this.desk.request("GET", resource(id), source, {
      signal,
    });
    if (result.workspace_id !== workspace)
      throw new DeskError(
        "Source not found in this workspace.",
        "NOT_FOUND",
        404,
      );
    return result;
  }
  rename(id: string, title: string, signal: AbortSignal) {
    return this.desk.request("PATCH", resource(id), source, {
      data: { title },
      signal,
    });
  }
  remove(id: string, signal: AbortSignal) {
    return this.desk.request("DELETE", resource(id), z.null(), { signal });
  }
  complete(id: string, version: number, signal: AbortSignal) {
    return this.desk.request(
      "POST",
      `${resource(id)}/versions/${version}/complete`,
      accepted,
      { signal, replay: true },
    );
  }
  add(
    workspace: string,
    id: string | undefined,
    data: SourceText,
    intent: string,
    signal: AbortSignal,
  ) {
    return this.desk.request(
      "POST",
      id ? `${resource(id)}/versions` : root(workspace),
      accepted,
      { data, intent, signal },
    );
  }

  async upload(options: {
    workspace: string;
    id?: string;
    file: File;
    metadata: Awaited<ReturnType<typeof fileMetadata>>;
    intent: string;
    signal: AbortSignal;
    priorAttempt: boolean;
    onProgress: (progress: UploadProgress) => void;
  }) {
    const {
      workspace,
      id,
      file,
      metadata,
      intent,
      signal,
      priorAttempt,
      onProgress,
    } = options;
    const path = id ? `${resource(id)}/versions` : `${root(workspace)}/uploads`;
    onProgress({ stage: "reserving" });
    const result = await this.desk.request("POST", path, reservation, {
      data: id ? { ...metadata, input_kind: "upload" } : metadata,
      intent,
      signal,
    });
    const complete = () => {
      onProgress({ stage: "confirming" });
      return this.complete(result.source_id, result.version, signal);
    };

    // Check the exact reserved revision before sending bytes again after an uncertain request.
    if (priorAttempt || result.target_status !== "pending_upload") {
      try {
        return await complete();
      } catch (error) {
        if (!(error instanceof DeskError) || error.code !== "UPLOAD_NOT_FOUND")
          throw error;
      }
    }
    onProgress({ stage: "transferring", percent: 0 });
    try {
      await this.storage.put(result.upload, file, signal, (percent) => {
        if (!signal.aborted) onProgress({ stage: "transferring", percent });
      });
    } catch (error) {
      if (
        !(error instanceof DeskError) ||
        (error.status !== 412 && !["NETWORK", "TIMEOUT"].includes(error.code))
      )
        throw error;
      try {
        return await complete();
      } catch (confirmation) {
        if (
          confirmation instanceof DeskError &&
          confirmation.code === "UPLOAD_NOT_FOUND"
        )
          throw error;
        throw confirmation;
      }
    }
    return complete();
  }
}
