import axios, { type AxiosInstance } from "axios";
import { z } from "zod";

const envelope = z.object({
  status: z.string(),
  message: z.string(),
  data: z.unknown(),
});
const fault = z.object({
  code: z.string(),
  fields: z
    .array(z.object({ field: z.string(), reason: z.string() }))
    .optional(),
  session_id: z.uuid().optional(),
});

export class DeskError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status = 0,
    readonly fields: Record<string, string> = {},
    readonly retryAfterMs?: number,
    readonly requestId?: string,
    readonly sessionId?: string,
  ) {
    super(message);
  }
}

export function retryAfter(value: unknown, now = Date.now()) {
  if (typeof value !== "string" || !value.trim()) return undefined;
  const delay = /^\d+$/.test(value.trim())
    ? Number(value) * 1000
    : Date.parse(value) - now;
  return Number.isFinite(delay) ? Math.max(0, delay) : undefined;
}

export function normalize(error: unknown): DeskError {
  if (error instanceof DeskError) return error;
  if (!axios.isAxiosError(error))
    return new DeskError("Something went wrong. Please try again.", "UNKNOWN");
  if (axios.isCancel(error))
    return new DeskError("Request cancelled.", "ABORTED");
  const response = error.response;
  if (!response) {
    return error.code === "ECONNABORTED" || error.code === "ETIMEDOUT"
      ? new DeskError("The request timed out. Please try again.", "TIMEOUT")
      : new DeskError(
          "Could not reach the service. Check your connection and try again.",
          "NETWORK",
        );
  }
  const body = envelope.safeParse(response.data);
  const detail = fault.safeParse(body.data?.data);
  const id = response.headers["x-request-id"];
  return new DeskError(
    detail.success && body.data?.status === "error"
      ? body.data.message
      : "The service could not complete the request.",
    detail.data?.code ?? "HTTP_ERROR",
    response.status,
    Object.fromEntries(
      detail.data?.fields?.map(({ field, reason }) => [field, reason]) ?? [],
    ),
    retryAfter(response.headers["retry-after"]),
    typeof id === "string" ? id : undefined,
    detail.data?.session_id,
  );
}

export function trustedUrl(value: string) {
  const url = URL.parse(value);
  const loopback =
    url && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    !url ||
    url.username ||
    url.password ||
    url.hash ||
    (url.protocol !== "https:" && !(loopback && url.protocol === "http:"))
  ) {
    throw new DeskError(
      "The service address is not configured correctly.",
      "CONFIG",
    );
  }
  return url;
}

export function deskClient(
  origin: string,
  credentials: boolean,
  timeout: number,
) {
  const client = axios.create({
    baseURL: origin,
    timeout,
    withCredentials: credentials,
  });
  client.interceptors.request.use((config) => {
    if (
      config.baseURL !== origin ||
      !config.url?.startsWith("/api/v1/") ||
      new URL(config.url, origin).origin !== origin
    ) {
      throw new DeskError("Invalid Desk request.", "CONFIG");
    }
    return config;
  });
  return client;
}

type RequestOptions = {
  data?: unknown;
  signal?: AbortSignal;
  intent?: string;
  cursor?: string | null;
  replay?: boolean;
  renewOnUnauthorized?: boolean;
};

export class DeskTransport {
  constructor(
    private readonly client: AxiosInstance,
    private readonly auth?: AuthTransport,
  ) {}

  async request<T>(
    method: string,
    url: string,
    schema: z.ZodType<T>,
    options: RequestOptions = {},
  ): Promise<T> {
    const auth = this.auth;
    const login = auth?.authorization();
    const send = async (token?: string) => {
      options.signal?.throwIfAborted();
      const result = await this.client.request<unknown>({
        method,
        url,
        data: options.data,
        signal: options.signal,
        params:
          options.cursor === undefined
            ? undefined
            : { limit: 20, cursor: options.cursor ?? undefined },
        headers: {
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...(options.intent ? { "Idempotency-Key": options.intent } : {}),
        },
      });
      if (login) auth?.assertCurrent(login.generation);
      const decoded = envelope.safeParse(result.data);
      const parsed = schema.safeParse(decoded.data?.data);
      if (decoded.data?.status !== "success" || !parsed.success) {
        throw new DeskError(
          "Desk returned an unexpected response.",
          "INVALID_RESPONSE",
        );
      }
      return parsed.data;
    };
    try {
      if (auth && !login)
        throw new DeskError("Sign in to continue.", "SIGNED_OUT", 401);
      if (auth && login && login.expiresAt <= Date.now())
        await auth.renew(login.generation, login.token);
      if (login) auth?.assertCurrent(login.generation);
      return await send(auth?.authorization()?.token);
    } catch (error) {
      if (options.signal?.aborted)
        throw new DeskError("Request cancelled.", "ABORTED");
      const failure = normalize(error);
      if (
        !auth ||
        !login ||
        failure.status !== 401 ||
        options.renewOnUnauthorized === false
      )
        throw failure;
      await auth.renew(login.generation, login.token);
      if (method !== "GET" && !options.intent && !options.replay) {
        throw new DeskError(
          "Your login was renewed. Submit again to continue.",
          "RETRY_WRITE",
        );
      }
      try {
        auth.assertCurrent(login.generation);
        return await send(auth.authorization()?.token);
      } catch (retryError) {
        if (options.signal?.aborted)
          throw new DeskError("Request cancelled.", "ABORTED");
        throw normalize(retryError);
      }
    }
  }
}

export type Identity = { user_id: string; onboarding: boolean };
export type AuthState =
  | { status: "restoring" | "anonymous" }
  | { status: "restore-error" | "logout-error"; error: DeskError }
  | { status: "ready"; identity: Identity };

const loginSchema = z.object({
  user_id: z.uuid(),
  onboarding: z.boolean(),
  access_token: z.string().min(1),
  token_type: z.literal("Bearer"),
  expires_in: z.number().positive(),
});
export const googleStart = z.object({
  url: z.url(),
  expires_in: z.number().positive(),
});
export type GoogleProof = { code: string; state: string };

export class AuthTransport {
  private state: AuthState = { status: "restoring" };
  private generation = 0;
  private token: string | undefined;
  private expiresAt = 0;
  private renewal?: Promise<void>;
  private channel?: BroadcastChannel;
  private listeners = new Set<() => void>();

  constructor(private readonly cookie: DeskTransport) {}

  snapshot = () => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private publish(state: AuthState) {
    this.state = state;
    for (const listener of this.listeners) listener();
  }

  listen() {
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel("samebench-login");
    this.channel = channel;
    channel.onmessage = ({ data }) => {
      if (data === "logout") this.clear();
    };
    return () => {
      channel.close();
      this.channel = undefined;
    };
  }

  private async lock<T>(action: () => Promise<T>): Promise<T> {
    return typeof navigator !== "undefined" && navigator.locks
      ? navigator.locks.request("samebench-cookie", action)
      : action();
  }

  authorization() {
    return this.token && this.state.status === "ready"
      ? {
          token: this.token,
          generation: this.generation,
          expiresAt: this.expiresAt,
        }
      : undefined;
  }

  assertCurrent(generation: number) {
    if (this.generation !== generation)
      throw new DeskError("The login changed.", "AUTH_CHANGED");
  }

  private clear() {
    this.generation++;
    this.token = undefined;
    this.renewal = undefined;
    this.publish({ status: "anonymous" });
  }

  private install(login: z.infer<typeof loginSchema>) {
    this.token = login.access_token;
    this.expiresAt = Date.now() + login.expires_in * 1000;
    this.publish({
      status: "ready",
      identity: { user_id: login.user_id, onboarding: login.onboarding },
    });
  }

  setOnboarding(generation: number, onboarding: boolean) {
    this.assertCurrent(generation);
    if (this.state.status === "ready") {
      this.publish({
        status: "ready",
        identity: { ...this.state.identity, onboarding },
      });
    }
  }

  renew(generation = this.generation, usedToken?: string) {
    this.assertCurrent(generation);
    if (usedToken && usedToken !== this.token) return Promise.resolve();
    if (this.renewal) return this.renewal;
    const user =
      this.state.status === "ready" ? this.state.identity.user_id : undefined;
    const renewing = this.lock(async () => {
      this.assertCurrent(generation);
      try {
        const login = await this.cookie.request(
          "POST",
          "/api/v1/auth/refresh",
          loginSchema,
        );
        this.assertCurrent(generation);
        if (user && user !== login.user_id) {
          this.clear();
          throw new DeskError(
            "The account changed. Sign in again.",
            "AUTH_CHANGED",
          );
        }
        this.install(login);
      } catch (error) {
        const failure = normalize(error);
        if (generation === this.generation) {
          if (failure.status === 401) this.clear();
          else if (!user)
            this.publish({ status: "restore-error", error: failure });
        }
        throw failure;
      }
    }).finally(() => {
      if (this.renewal === renewing) this.renewal = undefined;
    });
    this.renewal = renewing;
    return renewing;
  }

  async credentials(
    mode: "signin" | "signup",
    email: string,
    password: string,
  ) {
    const generation = this.generation;
    await this.lock(async () => {
      this.assertCurrent(generation);
      const login = await this.cookie.request(
        "POST",
        `/api/v1/auth/credential/${mode}`,
        loginSchema,
        {
          data: { email, password },
        },
      );
      this.assertCurrent(generation);
      this.clear();
      this.install(login);
    });
  }

  startGoogle(signal: AbortSignal) {
    return this.cookie.request(
      "GET",
      "/api/v1/auth/oauth/google",
      googleStart,
      { signal },
    );
  }

  async finishGoogle(data: GoogleProof) {
    const generation = this.generation;
    await this.lock(async () => {
      this.assertCurrent(generation);
      const login = await this.cookie.request(
        "POST",
        "/api/v1/auth/oauth/google/callback",
        loginSchema,
        { data },
      );
      this.assertCurrent(generation);
      this.clear();
      this.install(login);
    });
  }

  async logout() {
    this.clear();
    this.channel?.postMessage("logout");
    const generation = this.generation;
    this.publish({ status: "restoring" });
    try {
      await this.lock(() =>
        this.cookie.request("POST", "/api/v1/auth/logout", z.null()),
      );
      this.assertCurrent(generation);
      this.publish({ status: "anonymous" });
    } catch (error) {
      if (generation === this.generation)
        this.publish({ status: "logout-error", error: normalize(error) });
    }
  }
}
