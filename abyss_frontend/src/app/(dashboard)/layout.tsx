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
        <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
      {/* Any artifact card opens it full screen, over whatever page is open (?artifact=<id>). */}
      <Suspense>
        <ArtifactViewerHost />
      </Suspense>
    </div>
  );
}
