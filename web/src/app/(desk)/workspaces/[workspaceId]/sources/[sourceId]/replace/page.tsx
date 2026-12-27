import { Suspense } from "react";
import { ReplaceSource } from "@/components/sources/form";

type Props = PageProps<"/workspaces/[workspaceId]/sources/[sourceId]/replace">;
async function Content({ params }: Pick<Props, "params">) {
  const { sourceId, workspaceId } = await params;
  return <ReplaceSource workspace={workspaceId} id={sourceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading source…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
