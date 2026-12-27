import { Suspense } from "react";
import { Settings } from "@/components/profile/settings";

export default function Page() {
  return (
    <Suspense fallback={<output>Opening settings…</output>}>
      <Settings />
    </Suspense>
  );
}
