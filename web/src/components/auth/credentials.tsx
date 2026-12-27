"use client";

import { ArrowRight, Eye, EyeOff } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { startGoogleSignin } from "@/components/auth/google";
import { Failure, Field, inputState } from "@/components/ui";
import { useAction } from "@/hooks/actions";
import { useSDK } from "@/providers/services";
import { DeskError } from "@/sdk/http";
import { googleEnabled } from "@/sdk/oauth";

export function Credentials({ signup }: { signup?: boolean }) {
  const { auth } = useSDK();
  const action = useAction();
  const [visible, setVisible] = useState(false);
  const verb = signup ? "Create account" : "Sign in";

  return (
    <form
      className="auth-form"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const email = String(data.get("email")).trim();
        const password = String(data.get("password"));
        void action.run(async () => {
          if (signup && password !== data.get("confirm_password")) {
            throw new DeskError(
              "Check your passwords.",
              "VALIDATION_FAILED",
              422,
              { confirm_password: "Passwords must match." },
            );
          }
          await auth.credentials(signup ? "signup" : "signin", email, password);
        });
      }}
    >
      <h1 className="mb-2">
        {signup ? "Create your account" : "Welcome back"}
      </h1>
      <Field name="email" label="Email address" error={action.error}>
        <input
          {...inputState("email", action.error)}
          autoComplete="email"
          type="email"
          required
          maxLength={254}
        />
      </Field>
      <Field
        name="password"
        label="Password"
        error={action.error}
        hint={signup ? "Use at least 8 characters." : undefined}
      >
        <div className="relative">
          <input
            {...inputState("password", action.error, signup)}
            className="pr-13"
            type={visible ? "text" : "password"}
            autoComplete={signup ? "new-password" : "current-password"}
            required
            minLength={signup ? 8 : undefined}
            maxLength={128}
          />
          <button
            type="button"
            className="icon-button absolute top-0.5 right-1"
            aria-label={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
          >
            {visible ? <EyeOff size={18} /> : <Eye size={18} />}
          </button>
        </div>
      </Field>
      {signup && (
        <Field
          name="confirm_password"
          label="Confirm password"
          error={action.error}
        >
          <input
            {...inputState("confirm_password", action.error)}
            type={visible ? "text" : "password"}
            autoComplete="new-password"
            required
          />
        </Field>
      )}
      {action.error && <Failure error={action.error} />}
      <button
        type="submit"
        className="button mt-2"
        disabled={action.pending}
        aria-busy={action.pending}
      >
        <ArrowRight size={18} />
        {action.pending ? "Please wait…" : verb}
      </button>
      {googleEnabled && (
        <button
          className="button secondary"
          type="button"
          disabled={action.pending}
          onClick={() =>
            void action.run((signal) => startGoogleSignin(auth, signal))
          }
        >
          Continue with Google
        </button>
      )}
      <Link
        className="text-link py-2 text-center"
        href={signup ? "/sign-in" : "/sign-up"}
      >
        {signup
          ? "Already have an account? Sign in"
          : "New to Samebench? Create account"}
      </Link>
    </form>
  );
}
