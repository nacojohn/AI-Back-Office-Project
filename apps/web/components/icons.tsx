type IconProps = { className?: string };

const base = {
  fill: "none",
  stroke: "currentColor",
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

export function LogoIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 32 32" strokeWidth={2.4} className={className}>
      <rect x="4" y="6" width="24" height="20" rx="3" />
      <path d="M4 12h24M10 18h6M10 22h10" />
    </svg>
  );
}

export function CheckIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 20 20" strokeWidth={2} className={className}>
      <path d="M4 10l4 4 8-8" />
    </svg>
  );
}

export function ChevronRightIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 20 20" strokeWidth={2} className={className}>
      <path d="M8 5l5 5-5 5" />
    </svg>
  );
}

export function ArrowRightIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 20 20" strokeWidth={2} className={className}>
      <path d="M3 10h13M11 5l5 5-5 5" />
    </svg>
  );
}

export function ChatIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 24 24" strokeWidth={2} className={className}>
      <path d="M4 5h16v11H9l-5 4z" />
      <path d="M8 9h8M8 12h5" />
    </svg>
  );
}

export function FileIcon({ className }: IconProps) {
  return (
    <svg {...base} viewBox="0 0 24 24" strokeWidth={1.8} className={className}>
      <path d="M6 3h8l4 4v14H6z" />
      <path d="M14 3v4h4M9 12h6M9 16h6" />
    </svg>
  );
}
