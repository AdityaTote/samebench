import { Suspense } from "react";
import { SessionHistory } from "@/components/sessions/history";

type Props = PageProps<"/workspaces/[workspaceId]/sessions">;
async function Content({ params }: Pick<Props, "params">) {
  return <SessionHistory workspace={(await params).workspaceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading sessions…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
