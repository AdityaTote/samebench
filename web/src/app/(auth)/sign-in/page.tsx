import { AuthFrame } from "@/components/auth/auth-frame";
import { Credentials } from "@/components/auth/credentials";

export default function SignInPage() {
  return (
    <AuthFrame>
      <Credentials />
    </AuthFrame>
  );
}
