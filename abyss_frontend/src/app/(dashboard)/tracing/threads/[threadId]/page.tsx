import type { Metadata } from "next";
import { Suspense } from "react";

import { TraceThreadPage } from "@/components/pages/trace-detail";

export const metadata: Metadata = {
  title: "Conversation trace",
};

// Suspense: the chosen turn is read from the URL (nuqs).
const Page = async ({ params }: { params: Promise<{ threadId: string }> }) => {
  const { threadId } = await params;
  return (
    <Suspense>
      <TraceThreadPage threadId={threadId} />
    </Suspense>
  );
};

export default Page;
