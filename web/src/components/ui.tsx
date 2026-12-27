import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";
import { DeskError } from "@/sdk/http";

export function Brand({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="brand">
      <Image
        src="/brand/samebench.svg"
        alt=""
        width={38}
        height={30}
        priority
      />
      Samebench
    </Link>
  );
}

export function Field({
  name,
  label,
  error,
  children,
  hint,
}: {
  name: string;
  label: string;
  error?: DeskError | null;
  children: ReactNode;
  hint?: string;
}) {
  const message = error?.fields[name];
  return (
    <div className="field">
      <label htmlFor={name}>{label}</label>
      {children}
      {message ? (
        <span className="error" id={`${name}-help`}>
          {message}
        </span>
      ) : (
        hint && (
          <span className="meta font-normal" id={`${name}-help`}>
            {hint}
          </span>
        )
      )}
    </div>
  );
}

export function inputState(
  name: string,
  error: DeskError | null,
  hasHint = false,
) {
  return {
    id: name,
    name,
    "aria-invalid": Boolean(error?.fields[name]) || undefined,
    "aria-describedby":
      error?.fields[name] || hasHint ? `${name}-help` : undefined,
  };
}

export function Failure({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  const failure = error instanceof DeskError ? error : null;
  if (failure?.code === "ABORTED") return null;
  return (
    <div>
      <p className="error" role="alert">
        {failure?.message ?? "Something went wrong. Please try again."}
        {failure?.retryAfterMs
          ? ` Try again after ${Math.ceil(failure.retryAfterMs / 1000)} seconds.`
          : ""}
        {failure?.requestId ? ` Reference: ${failure.requestId}.` : ""}
      </p>
      {retry && (
        <button className="button secondary mt-3" type="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}
