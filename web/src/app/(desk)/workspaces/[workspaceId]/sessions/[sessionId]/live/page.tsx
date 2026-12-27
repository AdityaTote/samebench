import { Suspense } from "react";
import { Live } from "@/components/sessions/live";

type Props = PageProps<"/workspaces/[workspaceId]/sessions/[sessionId]/live">;
async function Content({ params }: Pick<Props, "params">) {
  const { workspaceId, sessionId } = await params;
  return <Live workspace={workspaceId} id={sessionId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading session…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
