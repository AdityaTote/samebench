import { AuthFrame } from "@/components/auth/auth-frame";
import { Credentials } from "@/components/auth/credentials";

export default function SignUpPage() {
  return (
    <AuthFrame>
      <Credentials signup />
    </AuthFrame>
  );
}
