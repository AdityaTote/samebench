"use client";

import { Check, UserRound } from "lucide-react";
import Image from "next/image";
import { useSearchParams } from "next/navigation";
import { type FormEvent, useRef, useState } from "react";
import { Dialog } from "@/components/confirm-dialog";
import { Failure, Field, inputState } from "@/components/ui";
import { ViewLinks } from "@/components/view-links";
import { useAction } from "@/hooks/actions";
import { useProfileSettings } from "@/hooks/profile";
import { useProfile } from "@/hooks/workspaces";
import { useCall } from "@/providers/call";
import { useSDK } from "@/providers/services";
import { googleDestination, googleEnabled } from "@/sdk/oauth";
import type { Profile, ProfilePatch } from "@/sdk/profile";
import { languages, teaching } from "./options";
import { Usage } from "./usage";

const views = [
  ["profile", "Profile"],
  ["usage", "Usage"],
] as const;

function ProfileForm({ profile }: { profile: Profile }) {
  const action = useAction();
  const { save } = useProfileSettings();
  const [saved, setSaved] = useState(false);
  const [photo, setPhoto] = useState<{ file: File; intent: string }>();
  const [removePhoto, setRemovePhoto] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const name = String(form.get("display_name") ?? "").trim() || null;
    const language = String(form.get("preferred_language") ?? "") || null;
    const prefs: NonNullable<ProfilePatch["preferences"]> = {};
    let preferencesChanged = false;
    for (const { key } of teaching) {
      const value = String(form.get(`preferences.${key}`) ?? "");
      if (value) prefs[key] = value;
      if (value !== (profile.preferences[key] ?? "")) preferencesChanged = true;
    }
    const input: ProfilePatch = {};
    if (name !== profile.display_name) input.display_name = name;
    if (language !== profile.preferred_language)
      input.preferred_language = language;
    if (preferencesChanged) input.preferences = prefs;
    if (removePhoto) input.avatar_upload_token = null;

    void action.run(async (signal) => {
      setSaved(false);
      if (!photo && !Object.keys(input).length) {
        setSaved(true);
        return;
      }
      await save(input, photo?.file ?? null, photo?.intent, signal);
      setPhoto(undefined);
      setRemovePhoto(false);
      if (fileInput.current) fileInput.current.value = "";
      setSaved(true);
    });
  }

  return (
    <form onSubmit={submit} onChange={() => setSaved(false)}>
      <fieldset disabled={action.pending} className="form-stack min-w-0">
        <div className="flex flex-wrap items-center gap-4">
          {profile.avatar_url && !removePhoto ? (
            <Image
              src={profile.avatar_url}
              unoptimized
              referrerPolicy="no-referrer"
              alt=""
              className="size-16 rounded-full object-cover"
              width={64}
              height={64}
            />
          ) : (
            <span className="grid size-16 shrink-0 place-items-center rounded-full bg-selected text-board">
              <UserRound size={28} aria-hidden="true" />
            </span>
          )}
          <div className="min-w-0 grow basis-48">
            <Field
              name="profile-photo"
              label="Profile photo"
              error={action.error}
              hint="PNG, JPEG or WebP up to 5 MB."
            >
              <input
                {...inputState("profile-photo", action.error, true)}
                ref={fileInput}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  setPhoto(
                    file ? { file, intent: crypto.randomUUID() } : undefined,
                  );
                  setRemovePhoto(false);
                }}
              />
            </Field>
            {(photo || profile.avatar_url) && (
              <button
                type="button"
                className="text-link mt-2 text-sm"
                onClick={() => {
                  setSaved(false);
                  if (photo) {
                    setPhoto(undefined);
                    if (fileInput.current) fileInput.current.value = "";
                  } else setRemovePhoto(!removePhoto);
                }}
              >
                {photo
                  ? "Clear selected photo"
                  : removePhoto
                    ? "Keep photo"
                    : "Remove photo"}
              </button>
            )}
            {removePhoto && (
              <p className="meta">Photo will be removed when you save.</p>
            )}
          </div>
        </div>
        <Field name="display_name" label="Display name" error={action.error}>
          <input
            {...inputState("display_name", action.error)}
            defaultValue={profile.display_name ?? ""}
            autoComplete="name"
            maxLength={80}
          />
        </Field>
        <Field
          name="preferred_language"
          label="Preferred language"
          error={action.error}
        >
          <select
            {...inputState("preferred_language", action.error)}
            defaultValue={profile.preferred_language ?? ""}
          >
            <option value="">No preference</option>
            {profile.preferred_language &&
              !languages.some(
                ([value]) => value === profile.preferred_language,
              ) && (
                <option value={profile.preferred_language}>
                  {profile.preferred_language}
                </option>
              )}
            {languages.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </Field>
        <h2 className="mt-4">Teaching preferences</h2>
        {teaching.map(({ key, label, options }) => {
          const name = `preferences.${key}`;
          const existing = profile.preferences[key];
          return (
            <Field key={key} name={name} label={label} error={action.error}>
              <select
                {...inputState(name, action.error)}
                defaultValue={existing ?? ""}
              >
                <option value="">No preference</option>
                {existing && !options.some(([value]) => value === existing) && (
                  <option value={existing}>{existing}</option>
                )}
                {options.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            </Field>
          );
        })}
        {action.error && <Failure error={action.error} />}
        <div className="flex flex-wrap items-center gap-4">
          <button type="submit" className="button" disabled={action.pending}>
            <Check size={18} />
            {action.pending ? "Saving…" : "Save changes"}
          </button>
          {saved && (
            <output className="text-sm text-board">Profile saved.</output>
          )}
        </div>
      </fieldset>
    </form>
  );
}

function LinkGoogle() {
  const { googleLink } = useSDK();
  const action = useAction();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className="text-link justify-self-start"
        onClick={() => setOpen(true)}
      >
        Link Google
      </button>
      {open && (
        <Dialog
          title="Link Google"
          onClose={() => {
            if (!action.pending) setOpen(false);
          }}
        >
          <form
            className="form-stack"
            onSubmit={(event) => {
              event.preventDefault();
              const password = String(
                new FormData(event.currentTarget).get("google-password"),
              );
              void action.run(async (signal) => {
                const result = await googleLink.start(password, signal);
                location.assign(googleDestination(result.url));
              });
            }}
          >
            <p className="muted">
              Confirm your Samebench password to link the Google account that
              uses your email address.
            </p>
            <Field name="google-password" label="Current password">
              <input
                id="google-password"
                name="google-password"
                type="password"
                autoComplete="current-password"
                required
                maxLength={128}
              />
            </Field>
            {action.error && <Failure error={action.error} />}
            <div className="flex flex-wrap gap-3">
              <button
                type="submit"
                className="button"
                disabled={action.pending}
              >
                {action.pending ? "Opening Google…" : "Continue to Google"}
              </button>
              <button
                type="button"
                className="button secondary"
                disabled={action.pending}
                onClick={() => setOpen(false)}
              >
                Cancel
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}

function AccountSettings({ email }: { email: string }) {
  const { auth } = useSDK();
  const { reset } = useProfileSettings();
  const { state } = useCall();
  const action = useAction();
  const [confirm, setConfirm] = useState(false);
  const inCall =
    state.phase !== "idle" &&
    state.phase !== "ended" &&
    !(state.phase === "failed" && state.confirmed);
  return (
    <section className="grid gap-4 border-t border-rule pt-6">
      <h2>Account</h2>
      <p className="muted [overflow-wrap:anywhere]">{email}</p>
      {googleEnabled && <LinkGoogle />}
      <button
        type="button"
        className="text-link justify-self-start"
        onClick={() => void auth.logout()}
      >
        Sign out
      </button>
      <button
        type="button"
        className="justify-self-start font-semibold text-danger underline-offset-4 hover:underline disabled:opacity-60"
        disabled={inCall}
        onClick={() => setConfirm(true)}
      >
        Reset profile
      </button>
      {inCall && (
        <p className="meta">
          End your current session before resetting your profile.
        </p>
      )}
      {confirm && (
        <Dialog
          title="Reset your profile?"
          onClose={() => {
            if (!action.pending) setConfirm(false);
          }}
        >
          <p className="mb-4">
            This clears your name, photo, language and teaching preferences and
            restarts setup. Your login, workspaces, lesson history and remaining
            time are preserved.
          </p>
          {action.error && <Failure error={action.error} />}
          <div className="mt-4 flex flex-wrap gap-3">
            <button
              type="button"
              className="button secondary"
              disabled={action.pending}
              onClick={() => setConfirm(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button danger"
              disabled={action.pending || inCall}
              onClick={() => void action.run(reset)}
            >
              {action.pending ? "Resetting…" : "Reset profile"}
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

function ProfileSettings() {
  const query = useProfile();
  return (
    <>
      {query.isPending && <output>Loading profile…</output>}
      {query.error && (
        <Failure error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && (
        <>
          <ProfileForm key={query.data.user_id} profile={query.data} />
          <AccountSettings email={query.data.email} />
        </>
      )}
    </>
  );
}

export function Settings() {
  const view = useSearchParams().get("view") === "usage" ? "usage" : "profile";
  return (
    <div className="page-stack max-w-[736px]">
      <h1>Settings</h1>
      <ViewLinks
        label="Settings sections"
        path="/settings"
        views={views}
        current={view}
      />
      {view === "usage" ? <Usage /> : <ProfileSettings />}
    </div>
  );
}
