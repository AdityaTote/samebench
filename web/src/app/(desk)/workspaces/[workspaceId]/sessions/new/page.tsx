import { Suspense } from "react";
import { Setup } from "@/components/sessions/setup";

type Props = PageProps<"/workspaces/[workspaceId]/sessions/new">;
async function Content({ params }: Pick<Props, "params">) {
  return <Setup workspace={(await params).workspaceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading session setup…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
