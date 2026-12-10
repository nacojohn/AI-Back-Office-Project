import { CheckIcon, LogoIcon } from "@/components/icons";
import { company } from "@/lib/mock-data";

const points = [
  "Flags explain what broke which policy, with the SOP section quoted.",
  "Reads QuickBooks only. Nothing is changed or blocked there.",
  "An onboarding assistant answers from the company SOPs.",
];

/** Two-column layout shared by Sign in and Create account. */
export function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen flex-wrap">
      <div className="flex flex-[1_1_480px] flex-col justify-between gap-12 bg-navy px-16 py-14 text-white">
        <div className="flex items-center gap-3">
          <LogoIcon className="size-8 text-brand-light" />
          <span className="font-display text-[22px] font-semibold">Back Office</span>
        </div>
        <div className="flex max-w-[520px] flex-col gap-6">
          <p className="font-display text-[40px] font-semibold leading-[48px]">
            Every QuickBooks transaction, checked against our own SOPs.
          </p>
          <p className="text-[17px] leading-7 text-[#c7d2e3]">
            {company.name} uses Back Office to catch duplicate payments, missing approvals and
            budget overruns, and to help new staff learn how we work.
          </p>
          <ul className="flex flex-col gap-3.5 text-[15px] leading-[22px] text-[#e4e9f2]">
            {points.map((p) => (
              <li key={p} className="flex items-start gap-3">
                <CheckIcon className="mt-px size-5 shrink-0 text-brand-light" />
                <span>{p}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-[13px] text-[#a9b6cc]">Demo environment. All data is fictional.</p>
      </div>
      <div className="flex flex-[1_1_560px] items-center justify-center px-8 py-14">
        <div className="card flex w-full max-w-[440px] flex-col gap-5 rounded-2xl p-10">
          {children}
        </div>
      </div>
    </div>
  );
}

export function AuthField({
  id,
  label,
  hint,
  ...input
}: { id: string; label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <input id={id} className="field" {...input} />
      {hint && <span className="text-[13px] leading-[19px] text-muted">{hint}</span>}
    </div>
  );
}

export function FormError({ message }: { message?: string }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-lg border border-danger-border bg-danger-bg px-3 py-2.5 text-sm text-danger-dark">
      {message}
    </p>
  );
}
