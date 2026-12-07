"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** The nearest scrolling ancestor: the details pane on wide screens, the page on phones. */
function scrollParent(node: HTMLElement | null): HTMLElement | null {
  for (let el = node?.parentElement ?? null; el; el = el.parentElement) {
    const { overflowY } = getComputedStyle(el);
    if (overflowY === "auto" || overflowY === "scroll") return el;
  }
  return null;
}

/**
 * Tabs for a page of sections under a sticky header: `active` is the section
 * under the header as the reader scrolls; `goTo` scrolls one smoothly into
 * place. Put `rootRef` on the page, `headerRef` on the sticky header,
 * `register(id)` on each section and `scrollMargin` in its scroll-margin-top.
 */
export function useScrollSpy<Id extends string>(ids: readonly Id[]) {
  const key = ids.join(",");
  const [active, setActive] = useState<Id>(ids[0]);
  const [headerHeight, setHeaderHeight] = useState<number>(0);
  const rootRef = useRef<HTMLElement>(null);
  const headerRef = useRef<HTMLDivElement>(null);
  const sections = useRef(new Map<Id, HTMLElement>());
  const refs = useRef(new Map<Id, (el: HTMLElement | null) => void>());
  // The section asked for: kept at the very end, where a short last section can't reach the top.
  const asked = useRef<Id | null>(null);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const observer = new ResizeObserver(() => setHeaderHeight(header.offsetHeight));
    observer.observe(header);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const scroller = scrollParent(rootRef.current);
    if (!scroller) return;
    const order = key.split(",") as Id[];
    let frame = 0;
    const measure = () => {
      frame = 0;
      const line = scroller.getBoundingClientRect().top + headerHeight + 24;
      let current = order[0];
      for (const id of order) {
        const el = sections.current.get(id);
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      const atEnd = scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2;
      if (atEnd && asked.current && order.includes(asked.current)) current = asked.current;
      setActive(current);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    // The reader scrolling by hand: the section asked for no longer applies.
    const forget = () => {
      asked.current = null;
    };
    measure();
    scroller.addEventListener("scroll", onScroll, { passive: true });
    scroller.addEventListener("wheel", forget, { passive: true });
    scroller.addEventListener("touchmove", forget, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      scroller.removeEventListener("scroll", onScroll);
      scroller.removeEventListener("wheel", forget);
      scroller.removeEventListener("touchmove", forget);
    };
  }, [key, headerHeight]);

  /** A stable ref callback for one section. */
  const register = useCallback((id: Id) => {
    let ref = refs.current.get(id);
    if (!ref) {
      ref = (el: HTMLElement | null) => {
        if (el) sections.current.set(id, el);
        else sections.current.delete(id);
      };
      refs.current.set(id, ref);
    }
    return ref;
  }, []);

  const goTo = useCallback((id: Id) => {
    asked.current = id;
    setActive(id);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Next frame: the section may only just have been expanded.
    requestAnimationFrame(() => sections.current.get(id)?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" }));
  }, []);

  return { active, goTo, register, rootRef, headerRef, scrollMargin: headerHeight + 8 };
}
