import { z } from "zod";
import { type AuthTransport, DeskError, type DeskTransport } from "./http";
import { fileMetadata, type StorageTransport, signedUpload } from "./storage";

const profile = z.object({
  user_id: z.uuid(),
  email: z.email(),
  display_name: z.string().nullable(),
  preferred_language: z.string().nullable(),
  preferences: z.record(z.string(), z.string()),
  avatar_url: z.url().nullable(),
  onboarding: z.boolean(),
});
export type Profile = z.infer<typeof profile>;
export type ProfileInput = {
  display_name: string;
  preferred_language?: string;
  preferences?: Partial<Record<"depth" | "pace" | "examples", string>>;
  avatar_upload_token?: string;
};
export type ProfilePatch = {
  display_name?: string | null;
  preferred_language?: string | null;
  preferences?: ProfileInput["preferences"] | null;
  avatar_upload_token?: string | null;
};

export function validateAvatar(file: File) {
  if (
    !["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    !file.size ||
    file.size > 5 * 1024 ** 2
  )
    throw new DeskError(
      "Choose a PNG, JPEG or WebP photo up to 5 MB.",
      "INVALID_AVATAR",
    );
}

export class ProfileService {
  constructor(
    private readonly desk: DeskTransport,
    private readonly auth: AuthTransport,
    private readonly storage: StorageTransport,
  ) {}
  get(signal: AbortSignal) {
    return this.desk.request("GET", "/api/v1/profile", profile, { signal });
  }
  async onboard(data: ProfileInput, signal: AbortSignal) {
    const login = this.auth.authorization();
    const result = await this.desk.request(
      "PATCH",
      "/api/v1/onboarding",
      profile,
      { data, signal },
    );
    if (login && !result.onboarding)
      this.auth.setOnboarding(login.generation, false);
    return result;
  }
  update(data: ProfilePatch, signal: AbortSignal) {
    return this.desk.request("PATCH", "/api/v1/profile", profile, {
      data,
      signal,
    });
  }
  async reset(signal: AbortSignal) {
    const login = this.auth.authorization();
    await this.desk.request("DELETE", "/api/v1/profile", z.null(), { signal });
    if (login) this.auth.setOnboarding(login.generation, true);
  }
  async avatar(file: File, intent: string, signal: AbortSignal) {
    validateAvatar(file);
    const data = await fileMetadata(file, file.type);
    const reservation = await this.desk.request(
      "POST",
      "/api/v1/profile/avatar/uploads",
      z.object({
        upload: signedUpload,
        avatar_upload_token: z.string().min(1),
      }),
      { data, intent, signal },
    );
    try {
      await this.storage.put(reservation.upload, file, signal);
    } catch (error) {
      // Create-only PUT can report 412 after a prior successful transfer.
      if (!(error instanceof DeskError) || error.status !== 412) throw error;
    }
    return reservation.avatar_upload_token;
  }
}
