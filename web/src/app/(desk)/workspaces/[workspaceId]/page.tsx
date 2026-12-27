import { Suspense } from "react";
import { WorkspaceOverview } from "@/components/workspaces/screens";

async function Overview({
  params,
}: Pick<PageProps<"/workspaces/[workspaceId]">, "params">) {
  const { workspaceId } = await params;
  return <WorkspaceOverview id={workspaceId} />;
}

export default function WorkspacePage({
  params,
}: PageProps<"/workspaces/[workspaceId]">) {
  return (
    <Suspense fallback={<output>Loading workspace…</output>}>
      <Overview params={params} />
    </Suspense>
  );
}
