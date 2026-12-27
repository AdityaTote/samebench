import { Suspense } from "react";
import { Sources } from "@/components/sources/list";

type Props = PageProps<"/workspaces/[workspaceId]/sources">;
async function Content({ params }: Pick<Props, "params">) {
  return <Sources id={(await params).workspaceId} />;
}
export default function Page({ params }: Props) {
  return (
    <Suspense fallback={<output>Loading sources…</output>}>
      <Content params={params} />
    </Suspense>
  );
}
