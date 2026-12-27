import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Headphones,
  NotebookPen,
} from "lucide-react";
import type { ReactNode } from "react";
import { Brand } from "@/components/ui";
import { AuthGate } from "@/providers/services";

export function AuthFrame({
  children,
  onboarding = false,
}: {
  children: ReactNode;
  onboarding?: boolean;
}) {
  return (
    <AuthGate mode={onboarding ? "onboarding" : "auth"}>
      <main className="auth-layout">
        <aside className="auth-feature">
          <Brand href="/sign-in" />
          <div className="my-auto grid max-w-[480px] gap-6 py-12">
            <p className="eyebrow">Your learning bench</p>
            <h2 className="text-[clamp(2rem,3.4vw,3rem)]">
              Bring what you want to understand.
            </h2>
            <div
              className="dot-paper flex min-h-58 items-center justify-around gap-3 px-3 text-board"
              aria-hidden="true"
            >
              <BookOpen size={45} strokeWidth={1.5} />
              <ArrowRight size={26} />
              <Headphones size={45} strokeWidth={1.5} />
              <ArrowLeft size={26} />
              <NotebookPen size={45} strokeWidth={1.5} />
            </div>
            <p className="font-annotation text-2xl text-accent">
              Your sources. A conversation. Notes to keep.
            </p>
          </div>
        </aside>
        <div className="auth-form-pane">
          <div className="mb-10 w-full max-w-[436px] md:hidden">
            <Brand href="/sign-in" />
          </div>
          {children}
        </div>
      </main>
    </AuthGate>
  );
}
