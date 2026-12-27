import axios from "axios";
import { z } from "zod";
import { DeskError, normalize, trustedUrl } from "./http";

export const signedUpload = z.object({
  method: z.literal("PUT"),
  url: z.url(),
  headers: z.record(z.string(), z.string()),
  expires_at: z.iso.datetime({ offset: true }),
});

export async function fileMetadata(file: File, mime: string) {
  const checksum = new Uint8Array(
    await crypto.subtle.digest("SHA-256", await file.arrayBuffer()),
  );
  return {
    filename: file.name,
    mime_type: mime,
    size_bytes: file.size,
    checksum_sha256: btoa(String.fromCharCode(...checksum)),
  };
}

export class StorageTransport {
  private readonly client = axios.create({
    timeout: 120_000,
    withCredentials: false,
    fetchOptions: { redirect: "error" },
  });

  async put(
    upload: z.infer<typeof signedUpload>,
    file: File,
    signal: AbortSignal,
    onProgress?: (percentage: number) => void,
  ) {
    const url = trustedUrl(upload.url);
    if (typeof location !== "undefined" && url.origin === location.origin) {
      throw new DeskError(
        "Source storage must use a separate origin.",
        "CONFIG",
      );
    }
    if (Date.parse(upload.expires_at) <= Date.now())
      throw new DeskError(
        "The upload link expired. Try uploading again.",
        "UPLOAD_EXPIRED",
      );
    const headers = Object.entries(upload.headers);
    if (
      headers.some(
        ([name]) =>
          !["content-type", "x-amz-checksum-sha256", "if-none-match"].includes(
            name.toLowerCase(),
          ),
      )
    ) {
      throw new DeskError(
        "Desk returned unexpected upload headers.",
        "INVALID_RESPONSE",
      );
    }
    try {
      await this.client.put(url.href, file, {
        // Browser fetch upload progress needs streaming request support (often
        // unavailable on HTTP/1.1 object stores). XHR reports native PUT progress.
        adapter: onProgress ? "xhr" : "fetch",
        headers: Object.fromEntries(headers),
        signal,
        onUploadProgress:
          onProgress &&
          (({ loaded }) =>
            onProgress(Math.min(100, Math.round((100 * loaded) / file.size)))),
      });
    } catch (error) {
      throw normalize(error);
    }
  }
}
