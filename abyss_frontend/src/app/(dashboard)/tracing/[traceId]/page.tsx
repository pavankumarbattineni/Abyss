import type { Metadata } from "next";
import { Suspense } from "react";

import { TraceDetailPage } from "@/components/pages/trace-detail";

export const metadata: Metadata = {
  title: "Trace",
};

// Suspense: the chosen run is read from the URL (nuqs).
const Page = async ({ params }: { params: Promise<{ traceId: string }> }) => {
  const { traceId } = await params;
  return (
    <Suspense>
      <TraceDetailPage traceId={traceId} />
    </Suspense>
  );
};

export default Page;
