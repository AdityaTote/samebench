import { z } from "zod";
import { DeskError, type DeskTransport } from "./http";
import { sessionResource } from "./sessions";
import { page, workspacePath } from "./workspaces";

const location = z.object({
  page: z.number().nullish(),
  slide: z.number().nullish(),
  section: z.string().nullish(),
  timestamp_ms: z.number().nonnegative().nullish(),
  start_seconds: z.number().nonnegative().nullish(),
  line_start: z.number().nullish(),
  line_end: z.number().nullish(),
});
const citation = location.extend({
  source_id: z.uuid(),
  version: z.number().int().positive(),
  title: z.string().nullish(),
  locations: z.array(location).optional(),
});
const turn = z.object({
  sequence_no: z.number().int(),
  speaker: z.enum(["user", "agent"]),
  content: z.string(),
  start_ms: z.number().nonnegative(),
  end_ms: z.number().nonnegative().nullable(),
  interrupted: z.boolean(),
  citations: z.array(citation),
});
const report = z.object({
  session_id: z.uuid(),
  title: z.string().nullable(),
  description: z.string().nullable(),
  summary: z.string(),
  detailed_notes_md: z.string().nullable(),
  key_points: z.array(z.string()),
  unresolved_questions: z.array(z.string()),
  revision_topics: z.array(z.string()),
  next_topics: z.array(z.string()),
  source_references: z.array(citation),
});
const postCall = z.object({
  session_id: z.uuid(),
  status: z.enum([
    "not_applicable",
    "pending",
    "processing",
    "completed",
    "partial",
    "failed",
  ]),
  tasks: z.object({
    archive_transcript: z.string(),
    conversation_synthesis: z.string(),
    learning_analysis: z.string(),
  }),
});
const artifact = z.discriminatedUnion("status", [
  z.object({ status: z.literal("completed"), artifact: report }),
  z.object({ status: z.enum(["pending", "failed"]), artifact: z.null() }),
]);
const transcriptPage = page(turn);
const reportsPage = page(report);

export type Citation = z.infer<typeof citation>;
export type TranscriptTurn = z.infer<typeof turn>;
export type Report = z.infer<typeof report>;

export class ResultService {
  constructor(private readonly desk: DeskTransport) {}

  progress(id: string, signal: AbortSignal) {
    return this.desk.request(
      "GET",
      `${sessionResource(id)}/post-call`,
      postCall,
      { signal },
    );
  }
  report(id: string, signal: AbortSignal) {
    return this.desk.request(
      "GET",
      `${sessionResource(id)}/artifacts`,
      artifact,
      { signal },
    );
  }
  transcript(id: string, cursor: string | null, signal: AbortSignal) {
    return this.desk.request(
      "GET",
      `${sessionResource(id)}/transcript`,
      transcriptPage,
      { cursor, signal },
    );
  }
  async exportTranscript(id: string, signal: AbortSignal) {
    const turns: TranscriptTurn[] = [];
    let cursor: string | null = null;
    do {
      const result = await this.transcript(id, cursor, signal);
      if (result.next_cursor !== null && result.next_cursor === cursor) {
        throw new DeskError(
          "Transcript pagination did not advance.",
          "INVALID_RESPONSE",
        );
      }
      turns.push(...result.items);
      cursor = result.next_cursor;
    } while (cursor !== null);
    return { session_id: id, turns };
  }
  workspaceReports(
    workspace: string,
    cursor: string | null,
    signal: AbortSignal,
  ) {
    return this.desk.request(
      "GET",
      `/api/v1${workspacePath(workspace)}/artifacts`,
      reportsPage,
      { cursor, signal },
    );
  }
}
