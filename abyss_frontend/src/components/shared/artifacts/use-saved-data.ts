"use client";

import { useCallback, useMemo, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { artifactKeys } from "@/lib/artifacts";
import type { SavedData } from "@/lib/code-preview";
import { artifactService } from "@/services";

/**
 * A page's or component's saved data (its localStorage, kept across visits and
 * versions): loaded before the page runs, and saved after each change it
 * reports, one save at a time with the latest waiting. Without it (it couldn't
 * be loaded) the page runs with storage for the visit only.
 */
export function useSavedData(id: string, enabled: boolean) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: artifactKeys.data(id),
    queryFn: () => artifactService.getData(id),
    enabled,
    refetchOnWindowFocus: false,
  });
  const queue = useRef<{ busy: boolean; next: SavedData | null; failing: boolean }>({ busy: false, next: null, failing: false });
  const save = useCallback(
    (data: SavedData) => {
      // Kept at once, so the next run (a reload, another version) starts from it.
      queryClient.setQueryData(artifactKeys.data(id), data);
      const q = queue.current;
      q.next = data;
      if (q.busy) return;
      q.busy = true;
      void (async () => {
        for (let sending = q.next; sending; sending = q.next) {
          q.next = null;
          try {
            await artifactService.saveData(id, sending);
            q.failing = false;
          } catch {
            if (!q.failing) toast.error("This page's changes couldn't be saved.");
            q.failing = true;
          }
        }
        q.busy = false;
      })();
    },
    [id, queryClient],
  );
  const saved = query.data;
  const storage = useMemo(() => (saved ? { saved, save } : undefined), [saved, save]);
  return { storage, loading: enabled && query.isPending };
}
