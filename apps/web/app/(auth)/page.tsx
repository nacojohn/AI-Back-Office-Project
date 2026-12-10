import { AuthShell } from "@/components/auth-shell";
import { SignInForm } from "@/components/sign-in-form";
import { company } from "@/lib/mock-data";

export default function SignInPage() {
  return (
    <AuthShell>
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[28px] font-semibold leading-9">Sign in</h1>
        <p className="text-[15px] leading-[22px] text-muted">Welcome back to {company.name}</p>
      </div>
      <SignInForm controller={company.controller} />
    </AuthShell>
  );
}
