import { Sidebar } from "@/components/sidebar";
import { requireUser } from "@/lib/auth/session";

// Every page here depends on the signed-in user, so the segment renders per
// request instead of streaming a static shell first.
export const instant = false;

/** Signed-in shell: checks the session, then shows the side menu. Each page
 *  renders its main area and, where the design has one, the assistant panel. */
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const user = await requireUser();
  return (
    <div className="flex min-h-screen">
      <Sidebar user={{ fullName: user.fullName || user.email, access: user.access }} />
      {children}
    </div>
  );
}
