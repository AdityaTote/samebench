"use client";

import { useEffect, useRef, useState } from "react";
import { type DeskError, normalize } from "@/sdk/http";

export function useAction() {
  const ref = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<DeskError | null>(null);
  useEffect(() => {
    mounted.current = true;
    setPending(Boolean(ref.current));
    return () => {
      mounted.current = false;
      ref.current?.abort();
    };
  }, []);
  async function run(action: (signal: AbortSignal) => Promise<void>) {
    if (ref.current) return;
    const controller = new AbortController();
    ref.current = controller;
    setPending(true);
    setError(null);
    try {
      await action(controller.signal);
    } catch (failure) {
      if (!controller.signal.aborted) setError(normalize(failure));
    } finally {
      ref.current = null;
      if (mounted.current) setPending(false);
    }
  }
  function cancel() {
    ref.current?.abort();
  }
  return { pending, error, run, cancel };
}

export function useIntent() {
  const intents = useRef(
    new Map<
      string,
      {
        fingerprint: string;
        key: string;
        startedAt: number;
      }
    >(),
  );
  function keyFor(fingerprint: string, group = "default") {
    const prior = intents.current.get(group);
    if (
      prior?.fingerprint !== fingerprint ||
      Date.now() - prior.startedAt >= 86_400_000
    ) {
      const key = crypto.randomUUID();
      intents.current.set(group, { fingerprint, key, startedAt: Date.now() });
      return key;
    }
    return prior.key;
  }
  return { keyFor, clear: () => intents.current.clear() };
}
