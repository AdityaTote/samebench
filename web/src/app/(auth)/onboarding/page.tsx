import { AuthFrame } from "@/components/auth/auth-frame";
import { OnboardingForm } from "@/components/onboarding/form";

export default function OnboardingPage() {
  return (
    <AuthFrame onboarding>
      <OnboardingForm />
    </AuthFrame>
  );
}
