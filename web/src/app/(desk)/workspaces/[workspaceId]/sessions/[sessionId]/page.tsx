import { Suspense } from "react";
import { SessionDetail } from "@/components/sessions/history";

type Props = PageProps<"/workspaces/[workspaceId]/sessions/[sessionId]">;
async function Content({ params }: Pick<Props, "params">) {
  const { workspaceId, sessionId } = await params;
  return <SessionDetail workspace={workspaceId} id={sessionId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading session…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
