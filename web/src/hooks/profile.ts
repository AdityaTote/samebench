"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useAccount, useSDK } from "@/providers/services";
import type { ProfileInput, ProfilePatch } from "@/sdk/profile";
import { profileKey } from "./workspaces";

export function useOnboarding() {
  const { profile } = useSDK();
  const query = useQueryClient();
  return {
    save: async (
      input: ProfileInput,
      photo: File | null,
      intent: string | undefined,
      signal: AbortSignal,
    ) => {
      const receipt =
        photo && intent
          ? await profile.avatar(photo, intent, signal)
          : undefined;
      const result = await profile.onboard(
        { ...input, avatar_upload_token: receipt },
        signal,
      );
      await query.cancelQueries({ queryKey: profileKey(result.user_id) });
      query.setQueryData(profileKey(result.user_id), result);
      return result;
    },
  };
}

export function useProfileSettings() {
  const user = useAccount();
  const { profile } = useSDK();
  const query = useQueryClient();
  const key = profileKey(user);
  return {
    save: async (
      data: ProfilePatch,
      photo: File | null,
      intent: string | undefined,
      signal: AbortSignal,
    ) => {
      const receipt =
        photo && intent
          ? await profile.avatar(photo, intent, signal)
          : undefined;
      const result = await profile.update(
        receipt ? { ...data, avatar_upload_token: receipt } : data,
        signal,
      );
      await query.cancelQueries({ queryKey: key });
      signal.throwIfAborted();
      query.setQueryData(key, result);
      return result;
    },
    reset: async (signal: AbortSignal) => {
      await profile.reset(signal);
      await query.cancelQueries({ queryKey: key });
      query.removeQueries({ queryKey: key });
    },
  };
}
