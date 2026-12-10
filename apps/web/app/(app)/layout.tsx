import { Sidebar } from "@/components/sidebar";

/** Signed-in shell: side menu, then each page renders its main area and,
 *  where the design has one, the assistant panel. */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      {children}
    </div>
  );
}
