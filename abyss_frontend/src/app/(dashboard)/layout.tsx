import { Suspense } from "react";

import { MobileTopBar, Sidebar } from "@/components/layout";
import { ArtifactViewerHost } from "@/components/shared/artifacts";

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="flex h-dvh">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <MobileTopBar />
        <div className="relative min-h-0 flex-1">
          <main className="h-full overflow-y-auto">{children}</main>
          {/* Any artifact card opens it here, over the page beside the sidebar (?artifact=<id>). */}
          <Suspense>
            <ArtifactViewerHost />
          </Suspense>
        </div>
      </div>
    </div>
  );
}
