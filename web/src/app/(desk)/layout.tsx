import { Suspense } from "react";
import { AppShell } from "@/components/shell/shell";
import { CallProvider } from "@/providers/call";
import { AuthGate } from "@/providers/services";

export default function DeskLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense
      fallback={
        <main className="gate">
          <output>Opening Samebench…</output>
        </main>
      }
    >
      <AuthGate mode="desk">
        <CallProvider>
          <AppShell>{children}</AppShell>
        </CallProvider>
      </AuthGate>
    </Suspense>
  );
}
