"use client";

import { ArrowRight, Check, UserRound } from "lucide-react";
import { useRef, useState } from "react";
import { languages, teaching } from "@/components/profile/options";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction } from "@/hooks/actions";
import { useOnboarding } from "@/hooks/profile";
import { useSDK } from "@/providers/services";
import { DeskError } from "@/sdk/http";
import { validateAvatar } from "@/sdk/profile";

export function OnboardingForm() {
  const { auth } = useSDK();
  const { save } = useOnboarding();
  const action = useAction();
  const [step, setStep] = useState(1);
  const [name, setName] = useState("");
  const [language, setLanguage] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [prefs, setPrefs] = useState({ depth: "", pace: "", examples: "" });
  const photoKey = useRef<string | undefined>(undefined);
  const heading = useRef<HTMLHeadingElement>(null);
  function go(next: number) {
    setStep(next);
    requestAnimationFrame(() => heading.current?.focus());
  }
  return (
    <section className="setup-frame" aria-labelledby="onboarding-title">
      <p className="eyebrow mt-9 mb-2">Step {step} of 2</p>
      <progress
        className="block h-1 w-full appearance-none overflow-hidden rounded bg-rule [&::-webkit-progress-bar]:bg-rule [&::-webkit-progress-value]:bg-board [&::-moz-progress-bar]:bg-board"
        value={step}
        max={2}
        aria-label={`Step ${step} of 2`}
      />
      <h1
        ref={heading}
        id="onboarding-title"
        tabIndex={-1}
        className="mt-8 mb-7"
      >
        {step === 1 ? "A little about you" : "How should we teach?"}
      </h1>
      <form
        className="form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          void action.run(async (signal) => {
            if (!name.trim()) {
              go(1);
              throw new DeskError(
                "Enter a display name.",
                "VALIDATION_FAILED",
                422,
                { display_name: "Enter a display name." },
              );
            }
            try {
              if (photo) validateAvatar(photo);
            } catch (error) {
              go(1);
              throw error;
            }
            if (step === 1) {
              go(2);
              return;
            }
            try {
              await save(
                {
                  display_name: name.trim(),
                  preferred_language: language || undefined,
                  preferences: {
                    depth: prefs.depth || undefined,
                    pace: prefs.pace || undefined,
                    examples: prefs.examples || undefined,
                  },
                },
                photo,
                photoKey.current,
                signal,
              );
            } catch (error) {
              if (
                error instanceof DeskError &&
                (error.fields.display_name ||
                  error.fields.preferred_language ||
                  ["INVALID_AVATAR", "UPLOAD_NOT_FOUND"].includes(error.code))
              )
                go(1);
              throw error;
            }
          });
        }}
      >
        {step === 1 ? (
          <>
            <div className="mb-3 flex items-start gap-4">
              <span className="grid size-16 shrink-0 place-items-center rounded-full bg-selected text-board">
                <UserRound size={28} />
              </span>
              <div className="min-w-0 grow">
                <Field name="avatar" label="Add a photo (optional)">
                  <input
                    id="avatar"
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(event) => {
                      setPhoto(event.target.files?.[0] ?? null);
                      photoKey.current = crypto.randomUUID();
                    }}
                  />
                </Field>
                {photo && (
                  <button
                    className="text-link mt-2 text-sm"
                    type="button"
                    onClick={() => {
                      setPhoto(null);
                      const input = document.getElementById("avatar");
                      if (input instanceof HTMLInputElement) input.value = "";
                    }}
                  >
                    Remove photo
                  </button>
                )}
              </div>
            </div>
            <Field
              name="display_name"
              label="Display name"
              error={action.error}
            >
              <input
                {...inputState("display_name", action.error)}
                autoComplete="name"
                maxLength={80}
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </Field>
            <Field
              name="preferred_language"
              label="Preferred language"
              error={action.error}
            >
              <select
                {...inputState("preferred_language", action.error)}
                value={language}
                onChange={(event) => setLanguage(event.target.value)}
              >
                <option value="">No preference</option>
                {languages.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
          </>
        ) : (
          <>
            <p className="muted">
              Choose what feels right for you. You can leave any preference
              open.
            </p>
            {teaching.map(({ key, label, options }) => (
              <Field
                key={key}
                name={`preferences.${key}`}
                label={label}
                error={action.error}
              >
                <select
                  {...inputState(`preferences.${key}`, action.error)}
                  value={prefs[key]}
                  onChange={(event) =>
                    setPrefs({ ...prefs, [key]: event.target.value })
                  }
                >
                  <option value="">No preference</option>
                  {options.map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              </Field>
            ))}
          </>
        )}
        {action.error && <Failure error={action.error} />}
        <div className="mt-3 flex flex-wrap gap-3">
          {step === 2 && (
            <button
              type="button"
              className="button secondary"
              disabled={action.pending}
              onClick={() => go(1)}
            >
              Back
            </button>
          )}
          <button
            type="submit"
            className="button grow"
            disabled={action.pending}
            aria-busy={action.pending}
          >
            {step === 1 ? <ArrowRight size={18} /> : <Check size={18} />}
            {step === 1
              ? "Continue"
              : action.pending
                ? "Saving…"
                : "Finish setup"}
          </button>
        </div>
        <button
          type="button"
          className="text-link justify-self-start text-sm"
          disabled={action.pending}
          onClick={() => void auth.logout()}
        >
          Sign out
        </button>
      </form>
    </section>
  );
}
