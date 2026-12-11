"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { signOutAction } from "@/app/actions/auth";
import { LogoIcon } from "@/components/icons";
import { clearChat } from "@/lib/chat-store";
import { clearOnboarding } from "@/lib/onboarding";

const mainLinks = [
  { href: "/overview", label: "Overview" },
  { href: "/transactions", label: "Transactions" },
  { href: "/flags", label: "Flags" },
];

const adminLinks = [
  { href: "/upload", label: "Upload" },
  { href: "/admin", label: "Admin settings" },
];

function NavLink({ href, label, count }: { href: string; label: string; count?: number | null }) {
  const active = usePathname() === href;
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={`flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm font-medium no-underline ${
        active
          ? "bg-brand-50 text-brand hover:text-brand"
          : "text-body hover:bg-[#eef2f6] hover:text-ink"
      }`}
    >
      {label}
      {count ? (
        <span className="ml-auto rounded-full bg-danger-bg px-2 py-0.5 text-xs font-semibold text-danger">
          {count}
        </span>
      ) : null}
    </Link>
  );
}

export function Sidebar({
  user,
  openFlags,
}: {
  user: { fullName: string; access: "admin" | "staff" };
  openFlags: number | null;
}) {
  const isAdmin = user.access === "admin";
  return (
    <nav
      aria-label="Main"
      className="sticky top-0 flex h-screen w-58 shrink-0 flex-col gap-1 border-r border-line bg-white px-4 py-6"
    >
      <div className="flex items-center gap-2.5 px-3 pb-5">
        <LogoIcon className="size-[26px] text-brand" />
        <span className="font-display text-lg font-semibold">Back Office</span>
      </div>
      {mainLinks.map((l) => (
        <NavLink key={l.href} {...l} count={l.href === "/flags" ? openFlags : undefined} />
      ))}
      {isAdmin && (
        <>
          <span className="eyebrow px-3 pb-1.5 pt-5">ADMIN</span>
          {adminLinks.map((l) => (
            <NavLink key={l.href} {...l} />
          ))}
        </>
      )}
      <div className="mt-auto flex flex-col gap-0.5 border-t border-line px-3 pt-4">
        <span className="text-sm font-semibold">{user.fullName}</span>
        <span className="text-[13px] text-muted">{isAdmin ? "Admin" : "Staff"}</span>
        <form
          action={signOutAction}
          onSubmit={() => {
            clearChat();
            clearOnboarding();
          }}
        >
          <button type="submit" className="flex h-8 cursor-pointer items-center text-[13px] text-muted hover:text-ink">
            Sign out
          </button>
        </form>
      </div>
    </nav>
  );
}
