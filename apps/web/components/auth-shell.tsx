import { CheckIcon, LogoIcon } from "@/components/icons";
import { company } from "@/lib/mock-data";

/** Where people ask for a password reset or an invite code. */
export const SUPPORT_EMAIL = "johnnnannaoji@gmail.com";

export function SupportEmailLink() {
  return (
    <a href={`mailto:${SUPPORT_EMAIL}`} className="font-medium">
      {SUPPORT_EMAIL}
    </a>
  );
}

const points: { title: string; body: string }[] = [
  {
    title: "Anomaly detection",
    body: "deterministic policy rules, plus robust z-scores and an Isolation Forest for spending patterns no single rule describes.",
  },
  {
    title: "RAG assistant",
    body: "SOPs are split into sections and embedded with gemini-embedding-001 into a pgvector index; answers stream from Gemini Flash or Claude Haiku.",
  },
  {
    title: "Grounded citations",
    body: "each citation is checked against the sections that were retrieved, and a question too far from any SOP gets a refusal instead of a guess.",
  },
  {
    title: "Explainable flags",
    body: "an LLM explains each flag with the SOP clause quoted, plus next steps and a draft follow-up email.",
  },
  {
    title: "Read-only by design",
    body: "QuickBooks data syncs through change data capture, and nothing is ever written back or blocked there.",
  },
];

const stack = ["RAG", "pgvector", "Gemini", "Claude", "Isolation Forest", "FastAPI", "Next.js", "QuickBooks API"];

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
            AI-powered transaction monitoring, grounded in our own SOPs.
          </p>
          <p className="text-[17px] leading-7 text-[#c7d2e3]">
            {company.name} runs every QuickBooks transaction through rule checks and anomaly
            detection, and answers policy questions with a RAG assistant that cites the exact SOP
            section.
          </p>
          <ul className="flex flex-col gap-3.5 text-[15px] leading-[22px] text-[#e4e9f2]">
            {points.map((p) => (
              <li key={p.title} className="flex items-start gap-3">
                <CheckIcon className="mt-px size-5 shrink-0 text-brand-light" />
                <span>
                  <span className="font-semibold text-white">{p.title}:</span> {p.body}
                </span>
              </li>
            ))}
          </ul>
          <ul aria-label="Technology" className="flex flex-wrap gap-2">
            {stack.map((t) => (
              <li
                key={t}
                className="rounded-full border border-[#3d5275] px-3 py-1 text-[13px] leading-[18px] text-[#c7d2e3]"
              >
                {t}
              </li>
            ))}
          </ul>
          <p className="text-[13px] leading-5 text-[#a9b6cc]">
            Measured on held-out months: 100% recall, 97.8% precision on planted anomalies · 31/31
            SOP sections retrieved and cited.
          </p>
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
}: { id: string; label: string; hint?: React.ReactNode } & React.InputHTMLAttributes<HTMLInputElement>) {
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
