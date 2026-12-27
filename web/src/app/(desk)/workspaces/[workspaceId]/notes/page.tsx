import { Suspense } from "react";
import { WorkspaceReports } from "@/components/sessions/review";

type Props = PageProps<"/workspaces/[workspaceId]/notes">;

async function Content({ params }: Pick<Props, "params">) {
  const { workspaceId } = await params;
  return <WorkspaceReports workspace={workspaceId} />;
}

export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Opening notes…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
