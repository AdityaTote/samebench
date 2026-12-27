import { z } from "zod";
import {
  DeskError,
  type DeskTransport,
  type GoogleProof,
  googleStart,
  trustedUrl,
} from "./http";

export const googleEnabled = process.env.NEXT_PUBLIC_GOOGLE_SIGN_IN === "true";

export function googleDestination(address: string) {
  const url = trustedUrl(address);
  if (
    url.origin !== "https://accounts.google.com" ||
    url.pathname !== "/o/oauth2/v2/auth"
  )
    throw new DeskError(
      "Desk returned an unexpected Google sign-in URL.",
      "INVALID_RESPONSE",
    );
  return url.href;
}

export class GoogleLinkService {
  constructor(private readonly desk: DeskTransport) {}

  start(password: string, signal: AbortSignal) {
    return this.desk.request(
      "POST",
      "/api/v1/auth/oauth/google/link",
      googleStart,
      {
        data: { password },
        signal,
        renewOnUnauthorized: false,
      },
    );
  }

  finish(data: GoogleProof) {
    return this.desk.request(
      "POST",
      "/api/v1/auth/oauth/google/link/callback",
      z.null(),
      {
        data,
        renewOnUnauthorized: false,
      },
    );
  }
}
