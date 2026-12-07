import type { Metadata } from "next";
import { Suspense } from "react";

import { TokenUsagePage } from "@/components/pages/token-usage";

export const metadata: Metadata = {
  title: "Token usage",
};

// A report beside Usage; padded as Usage is. Suspense: filters live in the URL (nuqs).
const Page = () => (
  <div className="p-4 sm:p-6">
    <Suspense>
      <TokenUsagePage />
    </Suspense>
  </div>
);

export default Page;
