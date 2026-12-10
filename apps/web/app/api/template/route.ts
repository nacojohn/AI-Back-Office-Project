import { readFile } from "node:fs/promises";
import path from "node:path";

import { getCurrentUser } from "@/lib/auth/session";

const FILE_NAME = "Transaction Upload Template.xlsx";
// The template lives in the repo's templates/ folder; next.config.ts traces it into the build.
const TEMPLATE = path.join(process.cwd(), "..", "..", "templates", FILE_NAME);

/** The blank upload template, for any signed-in user. */
export async function GET() {
  if (!(await getCurrentUser())) return Response.json({ detail: "Unauthorized" }, { status: 401 });
  const data = await readFile(TEMPLATE);
  return new Response(new Uint8Array(data), {
    headers: {
      "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "content-disposition": `attachment; filename="${FILE_NAME}"`,
      "cache-control": "private, no-store",
    },
  });
}
