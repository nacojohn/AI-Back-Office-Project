import { AuthShell, SupportEmailLink } from "@/components/auth-shell";
import { SignUpForm } from "@/components/sign-up-form";
import { PASSWORD_MIN_LENGTH } from "@/lib/auth/crypto";
import { company } from "@/lib/mock-data";

export default function SignUpPage() {
  return (
    <AuthShell>
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[28px] font-semibold leading-9">Create your account</h1>
        <p className="text-[15px] leading-[22px] text-muted">
          You need an invite code from the Controller, {company.controller}. Contact him to request one.
          <SupportEmailLink />.
        </p>
      </div>
      <SignUpForm minPasswordLength={PASSWORD_MIN_LENGTH} />
    </AuthShell>
  );
}
