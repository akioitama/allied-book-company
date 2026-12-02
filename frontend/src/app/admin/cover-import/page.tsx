import type { Metadata } from "next";
import { CoverImportDashboard } from "./CoverImportDashboard";

export const metadata: Metadata = {
  title: "Cover import",
  robots: { index: false, follow: false },
};

/**
 * Protected admin surface for the Amazon ISBN cover import.
 *
 * The page itself renders a sign-in form; all data comes from the FastAPI
 * backend (`/admin/cover-import/*`) with a short-lived signed token. No
 * service-role key, storage secret or database credential reaches the browser.
 */
export default function CoverImportPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-5 py-10 md:px-8">
      <CoverImportDashboard />
    </div>
  );
}
