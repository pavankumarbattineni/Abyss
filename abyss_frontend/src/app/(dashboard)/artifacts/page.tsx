import type { Metadata } from "next";
import { Suspense } from "react";

import { ArtifactsPage } from "@/components/pages/artifacts";

export const metadata: Metadata = {
  title: "Artifacts",
};

// Suspense: the page reads its filters from the URL (nuqs).
const Page = () => (
  <Suspense>
    <ArtifactsPage />
  </Suspense>
);

export default Page;
