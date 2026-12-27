"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Failure } from "@/components/ui";
import { learnerDestination, useAuth, useSDK } from "@/providers/services";
import { DeskError, type GoogleProof, normalize } from "@/sdk/http";
import { googleDestination } from "@/sdk/oauth";

const nextKey = "samebench-google-return";

export async function startGoogleSignin(
  auth: ReturnType<typeof useSDK>["auth"],
  signal: AbortSignal,
) {
  const result = await auth.startGoogle(signal);
  const destination = googleDestination(result.url);
  try {
    sessionStorage.setItem(
      nextKey,
      learnerDestination(new URLSearchParams(location.search).get("next")),
    );
  } catch {
    // Navigation works without browser storage.
  }
  location.assign(destination);
}

export function GoogleCallback({ linking = false }: { linking?: boolean }) {
  const sdk = useSDK();
  const auth = useAuth();
  const router = useRouter();
  const proof = useRef<GoogleProof | null>(null);
  const captured = useRef(false);
  const submitted = useRef(false);
  const [error, setError] = useState<DeskError>();
  const [linked, setLinked] = useState(false);
  const back = linking ? "/settings" : "/sign-in";

  useEffect(() => {
    if (!captured.current) {
      captured.current = true;
      const params = new URLSearchParams(location.search);
      history.replaceState(history.state, "", location.pathname);
      const [code, state] = [params.get("code"), params.get("state")];
      if (params.has("error")) {
        setError(
          new DeskError(
            "Google authorization was cancelled or declined.",
            "OAUTH_CANCELLED",
          ),
        );
      } else if (!code || !state) {
        setError(
          new DeskError(
            "This Google authorization is incomplete. Start again.",
            "INVALID_OAUTH_STATE",
          ),
        );
      } else {
        proof.current = { code, state };
      }
      if (!proof.current && !linking) void sdk.auth.renew().catch(() => {});
    }

    if (!proof.current || submitted.current) return;
    if (linking && auth.status !== "ready") return;

    const data = proof.current;
    proof.current = null;
    submitted.current = true;
    async function finish() {
      try {
        if (linking) {
          await sdk.googleLink.finish(data);
          setLinked(true);
        } else {
          await sdk.auth.finishGoogle(data);
          let destination = "/";
          try {
            destination = learnerDestination(sessionStorage.getItem(nextKey));
            sessionStorage.removeItem(nextKey);
          } catch {
            // Use the home page if browser storage is unavailable.
          }
          const state = sdk.auth.snapshot();
          router.replace(
            state.status === "ready" && state.identity.onboarding
              ? "/onboarding"
              : destination,
          );
        }
      } catch (failure) {
        setError(normalize(failure));
        if (!linking) void sdk.auth.renew().catch(() => {});
      }
    }
    void finish();
  }, [auth.status, linking, router, sdk]);

  const failure =
    error ??
    (linking && auth.status === "anonymous"
      ? new DeskError(
          "Sign in again and restart linking from Settings.",
          "SIGNED_OUT",
        )
      : undefined);
  return (
    <main className="gate">
      <h1>{linking ? "Link Google" : "Continue with Google"}</h1>
      {linked ? (
        <>
          <output>Google account linked.</output>
          <Link className="text-link" href="/settings">
            Return to Settings
          </Link>
        </>
      ) : failure ? (
        <>
          {failure.code === "LINK_REQUIRED" ? (
            <p role="alert">
              An account already uses this email. Sign in with your password,
              then link Google in Settings.
            </p>
          ) : (
            <Failure error={failure} />
          )}
          <Link className="text-link" href={back}>
            {linking ? "Return to Settings" : "Return to sign in"}
          </Link>
        </>
      ) : linking && auth.status === "restore-error" ? (
        <Failure
          error={auth.error}
          retry={() => void sdk.auth.renew().catch(() => {})}
        />
      ) : (
        <output>
          {linking
            ? "Confirming your existing login…"
            : "Completing Google sign-in…"}
        </output>
      )}
    </main>
  );
}
