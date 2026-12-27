import { Suspense } from "react";
import { EditWorkspace } from "@/components/workspaces/form";

type Props = PageProps<"/workspaces/[workspaceId]/settings">;
async function Content({ params }: Pick<Props, "params">) {
  return <EditWorkspace id={(await params).workspaceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading workspace…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
