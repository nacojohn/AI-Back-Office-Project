import type { Severity } from "@/lib/mock-data";

const pill: Record<Severity, string> = {
  high: "bg-danger-bg text-danger",
  medium: "bg-warn-bg text-warn",
  low: "bg-[#f2f4f7] text-body",
};

const text: Record<Severity, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-body",
};

const label: Record<Severity, string> = { high: "High", medium: "Medium", low: "Low" };

export function SeverityPill({
  severity,
  children,
  size = "md",
}: {
  severity: Severity;
  children?: React.ReactNode;
  size?: "sm" | "md";
}) {
  const pad = size === "sm" ? "px-2 py-[3px]" : "px-2.5 py-1";
  return (
    <span className={`inline-block rounded-full text-xs font-semibold ${pad} ${pill[severity]}`}>
      {children ?? label[severity]}
    </span>
  );
}

export function SeverityLabel({ severity }: { severity: Severity }) {
  return (
    <span className={`text-xs font-semibold ${text[severity]}`}>
      {label[severity].toUpperCase()}
    </span>
  );
}

export function StatusPill({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded-full bg-ok-bg px-2.5 py-1 text-xs font-semibold text-ok">
      {children}
    </span>
  );
}

export function SourceTag({ children }: { children: React.ReactNode }) {
  return (
    <span className="self-start rounded-md bg-brand-50 px-2 py-[3px] text-xs font-semibold text-brand">
      {children}
    </span>
  );
}
