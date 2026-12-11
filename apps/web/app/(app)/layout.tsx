import { Sidebar } from "@/components/sidebar";
import type { User } from "@/lib/auth/core";
import { requireUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import type { FlagPage } from "@/lib/flags";

// Every page here depends on the signed-in user, so the segment renders per
// request instead of streaming a static shell first.
export const instant = false;

/** Open flags for the menu's badge; none shown when the backend can't be reached. */
async function openFlags(user: User): Promise<number | null> {
  try {
    const res = await callBackend(user, "flags?status=open&page_size=1");
    return res.ok ? ((await res.json()) as FlagPage).counts.open : null;
  } catch {
    return null;
  }
}

/** Signed-in shell: checks the session, then shows the side menu. Each page
 *  renders its main area and, where the design has one, the assistant panel. */
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const user = await requireUser();
  return (
    <div className="flex min-h-screen">
      <Sidebar
        user={{ fullName: user.fullName || user.email, access: user.access }}
        openFlags={await openFlags(user)}
      />
      {children}
    </div>
  );
}
