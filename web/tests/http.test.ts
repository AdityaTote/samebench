import assert from "node:assert/strict";
import { test } from "node:test";
import axios, { type AxiosAdapter, AxiosError, type AxiosHeaders } from "axios";
import { z } from "zod";
import {
  AuthTransport,
  DeskError,
  DeskTransport,
  retryAfter,
  trustedUrl,
} from "../src/sdk/http";

const user = "80000000-0000-4000-8000-000000000001";
function login(token: string) {
  return {
    user_id: user,
    onboarding: false,
    token_type: "Bearer",
    access_token: token,
    expires_in: 1000,
  };
}
function adapter(
  handler: (path: string, headers: AxiosHeaders) => Promise<[number, unknown]>,
): AxiosAdapter {
  return async (config) => {
    const [status, data] = await handler(config.url ?? "", config.headers);
    const response = {
      status,
      statusText: String(status),
      config,
      headers: {},
      data: {
        status: status < 400 ? "success" : "error",
        message: "Desk response",
        data,
      },
    };
    if (status >= 400)
      throw new AxiosError(
        "Controlled HTTP failure",
        undefined,
        config,
        undefined,
        response,
      );
    return response;
  };
}

test("ten concurrent expired reads share one rotation and replay once", async () => {
  let renewals = 0;
  let stale = 0;
  const auth = new AuthTransport(
    new DeskTransport(
      axios.create({
        adapter: adapter(async () => [200, login(`token-${++renewals}`)]),
      }),
    ),
  );
  await auth.renew();
  const api = new DeskTransport(
    axios.create({
      adapter: adapter(async (_path, headers) => {
        if (headers.get("Authorization") === "Bearer token-1") {
          stale++;
          return [401, { code: "UNAUTHORIZED" }];
        }
        assert.equal(headers.get("Authorization"), "Bearer token-2");
        return [200, "confirmed"];
      }),
    }),
    auth,
  );
  const values = await Promise.all(
    Array.from({ length: 10 }, () =>
      api.request("GET", "/api/v1/workspaces", z.string()),
    ),
  );
  assert.equal(stale, 10);
  assert.equal(renewals, 2);
  assert.deepEqual(values, Array(10).fill("confirmed"));
});

test("late renewal cannot restore a signed-out identity", async () => {
  let finish: (value: [number, unknown]) => void = () => {};
  const deferred = new Promise<[number, unknown]>((resolve) => {
    finish = resolve;
  });
  const auth = new AuthTransport(
    new DeskTransport(
      axios.create({
        adapter: adapter(async (path) =>
          path.endsWith("/refresh") ? deferred : [200, null],
        ),
      }),
    ),
  );
  const renewal = assert.rejects(auth.renew(), { code: "AUTH_CHANGED" });
  await auth.logout();
  finish([200, login("late-token")]);
  await renewal;
  assert.equal(auth.snapshot().status, "anonymous");
  assert.equal(auth.authorization(), undefined);
});

test("unsafe writes are not replayed after authorization changes", async () => {
  let writes = 0;
  const auth = new AuthTransport(
    new DeskTransport(
      axios.create({
        adapter: adapter(async () => [200, login("token")]),
      }),
    ),
  );
  await auth.renew();
  const api = new DeskTransport(
    axios.create({
      adapter: adapter(async () => {
        writes++;
        return [401, { code: "UNAUTHORIZED" }];
      }),
    }),
    auth,
  );
  await assert.rejects(api.request("PATCH", "/api/v1/profile", z.null()), {
    code: "RETRY_WRITE",
  });
  assert.equal(writes, 1);
});

test("public endpoint validation and retry delay parsing", () => {
  assert.equal(
    trustedUrl("http://localhost:8080").origin,
    "http://localhost:8080",
  );
  assert.throws(() => trustedUrl("http://example.com"), DeskError);
  assert.throws(() => trustedUrl("https://user@example.com"), DeskError);
  assert.equal(retryAfter("3"), 3000);
  assert.equal(retryAfter("Thu, 01 Jan 1970 00:00:05 GMT", 1000), 4000);
  assert.equal(retryAfter("garbage"), undefined);
});
