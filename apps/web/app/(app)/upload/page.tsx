import { AccuracyReport } from "@/components/accuracy-report";
import { LabelsUpload } from "@/components/labels-upload";
import { PageHeader } from "@/components/page-header";
import { UploadFlow } from "@/components/upload-flow";
import { requireAdmin } from "@/lib/auth/session";

export default async function UploadPage() {
  await requireAdmin();
  return (
    <main className="flex min-w-0 max-w-[1120px] flex-1 flex-col gap-6 px-10 py-8">
      <PageHeader
        title="Upload transactions"
        subtitle="Rows are checked here first. Nothing is written to QuickBooks until you confirm."
        actions={
          <a href="/api/template" download className="text-sm font-semibold">
            Download template (.xlsx)
          </a>
        }
      />
      <UploadFlow />
      <LabelsUpload />
      <AccuracyReport />
    </main>
  );
}
