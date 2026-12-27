import axios from "axios";
import { z } from "zod";
import { DeskError, normalize, trustedUrl } from "./http";
import type { Grant } from "./sessions";

const answer = z.object({
  type: z.literal("answer"),
  sdp: z.string().min(1),
  pc_id: z.string().min(1),
});

export class VoiceService {
  private readonly client = axios.create({
    adapter: "fetch",
    withCredentials: false,
    fetchOptions: { redirect: "error" },
  });
  readonly enabled: boolean;

  constructor(private readonly origin: string | undefined) {
    const address = origin ? URL.parse(origin) : null;
    this.enabled = Boolean(
      address &&
        address.pathname === "/" &&
        origin === address.origin &&
        (address.protocol === "https:" ||
          (address.protocol === "http:" &&
            ["localhost", "127.0.0.1", "[::1]"].includes(address.hostname))),
    );
  }

  async offer(voice: Grant["voice"], sdp: string, signal: AbortSignal) {
    const url = trustedUrl(voice.signaling_url);
    if (!this.enabled || url.origin !== this.origin) {
      throw new DeskError(
        "The voice server address is not configured for this deployment.",
        "VOICE_CONFIG",
      );
    }
    try {
      const response = await this.client.post<unknown>(
        url.href,
        { type: "offer", sdp },
        {
          headers: {
            Authorization: `Bearer ${voice.join_token}`,
            "Content-Type": "application/json",
          },
          signal,
          timeout: Math.min(20_000, voice.expires_in * 1000),
        },
      );
      const parsed = answer.safeParse(response.data);
      if (!parsed.success)
        throw new DeskError(
          "Tutor returned an invalid WebRTC answer.",
          "INVALID_ANSWER",
        );
      return parsed.data;
    } catch (error) {
      throw normalize(error);
    }
  }
}
