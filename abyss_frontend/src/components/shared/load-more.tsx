"use client";

import { useEffect, useRef } from "react";

import { cn } from "@/lib/utils";

/**
 * Loads the next page of a list when this marker scrolls into view (or is
 * already in view): place it at the end the list grows from. `active`: there
 * is more and nothing is loading -- each time it turns true again the marker is
 * looked at afresh, so a short page that leaves it visible loads the next one.
 */
export function LoadMore({ onLoad, active, className }: { onLoad: () => void; active: boolean; className?: string }) {
  const marker = useRef<HTMLDivElement>(null);
  const load = useRef(onLoad);
  useEffect(() => {
    load.current = onLoad;
  });
  useEffect(() => {
    const node = marker.current;
    if (!node || !active) return;
    const observer = new IntersectionObserver(([entry]) => entry.isIntersecting && load.current(), { rootMargin: "160px" });
    observer.observe(node);
    return () => observer.disconnect();
  }, [active]);
  return <div ref={marker} aria-hidden="true" className={cn("h-px w-full shrink-0", className)} />;
}
