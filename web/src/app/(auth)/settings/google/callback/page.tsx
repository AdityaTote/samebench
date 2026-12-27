import { GoogleCallback } from "@/components/auth/google";

export const metadata = { referrer: "no-referrer" } as const;

export default function Page() {
  return <GoogleCallback linking />;
}
