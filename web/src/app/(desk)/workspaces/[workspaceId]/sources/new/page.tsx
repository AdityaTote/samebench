import { Suspense } from "react";
import { SourceForm } from "@/components/sources/form";

type Props = PageProps<"/workspaces/[workspaceId]/sources/new">;
async function Content({ params }: Pick<Props, "params">) {
  return <SourceForm workspace={(await params).workspaceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading workspace…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
