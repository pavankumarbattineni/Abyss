"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, ImageOff } from "lucide-react";

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui";
import { cn } from "@/lib/utils";
import { galleryFrame } from "@/lib/visuals/gallery-frame";
import { GALLERY_PREVIEW, imageLayout, largerImage } from "@/lib/visuals/image-layout";
import { PROXIED_IMAGE, type ImageData, type WikimediaImage } from "@/lib/visuals/schemas";
import { RichText } from "./rich-text";

/** Where the browser loads an image: Wikimedia directly, a web image through our proxy. */
function imageAddress(src: string): string {
  return PROXIED_IMAGE.test(src) ? `${process.env.NEXT_PUBLIC_API_URL}/api/v1/images/proxy?t=${encodeURIComponent(src)}` : src;
}

/** The site an image is credited to: the one the search named (a Wikipedia poster,
 *  a web image's site); otherwise Wikimedia Commons for its own files, or -- when the
 *  model left the site out -- the page's. */
function sourceOf(image: WikimediaImage): string {
  if (image.source) return image.source;
  if (!PROXIED_IMAGE.test(image.src)) return "Wikimedia Commons";
  try {
    return new URL(image.page ?? "").hostname.replace(/^www\./, "") || "the web";
  } catch {
    return "the web";
  }
}

/** "Author · licence" -- a web image is always credited to its owner, even if the model dropped the licence. */
function creditOf(image: WikimediaImage): string {
  const license = image.license || (PROXIED_IMAGE.test(image.src) ? "© its owner" : undefined);
  return [image.author, license].filter(Boolean).join(" · ");
}

/** A Wikimedia file's own name ("Edinburgh Castle from Grass Market"), for a picture
 *  the model gave no words to; undefined for web images (their address is a token). */
function fileName(image: WikimediaImage): string | undefined {
  if (PROXIED_IMAGE.test(image.src)) return undefined;
  const last = image.src.split("/").at(-1) ?? "";
  try {
    const name = decodeURIComponent(last).replace(/^\d+px-/, "").replace(/\.\w+$/, "").replace(/_/g, " ").trim();
    return name || undefined;
  } catch {
    return undefined;
  }
}

function altOf(image: WikimediaImage, title?: string): string {
  return image.alt ?? image.caption ?? image.name ?? fileName(image) ?? title ?? `Image from ${sourceOf(image)}`;
}

// Wikimedia's image servers throttle a burst of downloads (HTTP 429): a
// failed image is loaded again after these pauses before it counts as failed.
const RETRY_DELAYS_MS = [2000, 5000, 10000];

/** An image's load attempt (a new <img> per attempt, so the browser asks again) and whether it finally failed. */
function useRetried() {
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const onError = () => {
    if (attempt >= RETRY_DELAYS_MS.length) {
      setFailed(true);
      return;
    }
    timer.current = window.setTimeout(() => setAttempt((a) => a + 1), RETRY_DELAYS_MS[attempt]);
  };
  return { attempt, failed, onError };
}

/** The credit line, linked to the image's page. */
function Credit({ image, className }: { image: WikimediaImage; className?: string }) {
  const credit = creditOf(image);
  if (!credit) return null;
  const text = `${credit}, via ${sourceOf(image)}`;
  return (
    <span className={cn("block text-xs text-muted-foreground", className)}>
      {image.page ? (
        <a href={image.page} target="_blank" rel="noopener noreferrer" className="underline decoration-border underline-offset-2 hover:text-foreground">
          {text}
        </a>
      ) : (
        text
      )}
    </span>
  );
}

/**
 * One picture as a tile: cropped to fill its box (every tile of a layout the
 * same shape), opening the viewer when clicked. `children` is drawn over it
 * (a "+N" badge). A picture that won't load says so in its place.
 */
function Tile({
  image,
  title,
  onOpen,
  onShape,
  className,
  style,
  children,
}: {
  image: WikimediaImage;
  title?: string;
  onOpen: () => void;
  /** Reports the picture's own shape (width / height) once loaded. */
  onShape?: (ratio: number) => void;
  className?: string;
  style?: CSSProperties;
  children?: ReactNode;
}) {
  const { attempt, failed, onError } = useRetried();
  const alt = altOf(image, title);
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`Open image: ${alt}`}
      className={cn(
        "group/tile relative block w-full overflow-hidden rounded-xl bg-muted/50 outline-none",
        "focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
        className,
      )}
      style={style}
    >
      {failed ? (
        <span className="absolute inset-0 flex flex-col items-center justify-center gap-1 p-2 text-center text-[11px] text-muted-foreground">
          <ImageOff className="size-4" aria-hidden="true" />
          Couldn&apos;t load from {sourceOf(image)}
        </span>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- a remote, credited image shown as is
        <img
          key={attempt}
          src={imageAddress(image.src)}
          alt={alt}
          loading="lazy"
          referrerPolicy="no-referrer"
          crossOrigin="anonymous"
          onError={onError}
          onLoad={(e) => {
            const { naturalWidth: w, naturalHeight: h } = e.currentTarget;
            if (w > 0 && h > 0) onShape?.(w / h);
          }}
          className="absolute inset-0 size-full object-cover transition-transform duration-300 motion-safe:group-hover/tile:scale-[1.02]"
        />
      )}
      {children}
    </button>
  );
}

/** "+5" over the last tile shown: how many more open in the viewer. */
function MoreBadge({ count }: { count: number }) {
  return (
    <span className="absolute right-2 bottom-2 rounded-full bg-black/60 px-2 py-0.5 text-xs font-medium text-white tabular-nums backdrop-blur-sm">
      +{count}
    </span>
  );
}

/** The shape a layout's tiles share, from the pictures in it: posters get tall
 *  tiles, landscapes wide ones (lib/visuals/gallery-frame.ts). */
function useFrame() {
  const [shapes, setShapes] = useState<Record<number, number>>({});
  const report = (i: number) => (ratio: number) =>
    setShapes((prev) => (prev[i] === ratio ? prev : { ...prev, [i]: ratio }));
  return { frame: galleryFrame(Object.values(shapes)), report };
}

type LayoutProps = { images: WikimediaImage[]; title?: string; open: (index: number) => void };

/** Two or three pictures side by side, no scrolling. */
function Side({ images, title, open }: LayoutProps) {
  const { frame, report } = useFrame();
  return (
    <div className={cn("grid gap-2", images.length === 2 ? "grid-cols-2" : "grid-cols-3")}>
      {images.map((image, i) => (
        <Tile
          key={`${image.src}-${i}`}
          image={image}
          title={title}
          onOpen={() => open(i)}
          onShape={report(i)}
          style={{ aspectRatio: frame }}
        />
      ))}
    </div>
  );
}

/** Four to eight pictures: a row that scrolls sideways, three in view, snapping
 *  to each (swipe, trackpad, the arrows, or ← → when focused). */
function Row({ images, title, open }: LayoutProps) {
  const { frame, report } = useFrame();
  const rowRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ start: true, end: false });
  const measure = () => {
    const row = rowRef.current;
    if (!row) return;
    setEdges({ start: row.scrollLeft <= 2, end: row.scrollLeft + row.clientWidth >= row.scrollWidth - 2 });
  };
  useEffect(() => {
    measure();
    const row = rowRef.current;
    if (!row) return;
    const observer = new ResizeObserver(measure);
    observer.observe(row);
    return () => observer.disconnect();
  }, []);
  const step = (direction: 1 | -1) => {
    const row = rowRef.current;
    if (!row) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    row.scrollBy({ left: direction * row.clientWidth, behavior: reduce ? "auto" : "smooth" });
  };
  const arrow =
    "absolute top-1/2 z-10 grid size-8 -translate-y-1/2 place-items-center rounded-full border border-border " +
    "bg-background/90 text-foreground shadow-sm backdrop-blur-sm hover:bg-background";
  return (
    <div className="relative" role="group" aria-roledescription="carousel" aria-label={title ?? "Images"}>
      <div
        ref={rowRef}
        onScroll={measure}
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "ArrowRight") step(1);
          else if (e.key === "ArrowLeft") step(-1);
          else return;
          e.preventDefault();
        }}
        className={cn(
          "flex snap-x snap-mandatory gap-2 overflow-x-auto overscroll-x-contain rounded-xl outline-none",
          "[scrollbar-width:none] focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-scrollbar]:hidden",
        )}
      >
        {images.map((image, i) => (
          <div
            key={`${image.src}-${i}`}
            className="w-[calc((100%-1rem)/3)] shrink-0 snap-start"
            aria-label={`${i + 1} of ${images.length}`}
          >
            <Tile image={image} title={title} onOpen={() => open(i)} onShape={report(i)} style={{ aspectRatio: frame }} />
          </div>
        ))}
      </div>
      {!edges.start && (
        <button type="button" aria-label="Previous images" onClick={() => step(-1)} className={cn(arrow, "left-2")} data-export-skip="">
          <ChevronLeft className="size-4" />
        </button>
      )}
      {!edges.end && (
        <button type="button" aria-label="Next images" onClick={() => step(1)} className={cn(arrow, "right-2")} data-export-skip="">
          <ChevronRight className="size-4" />
        </button>
      )}
    </div>
  );
}

/** One large picture and two stacked beside it; the rest open in the viewer from the "+N". */
function Hero({ images, title, open }: LayoutProps) {
  const rest = images.length - 3;
  return (
    <div className="grid aspect-[4/3] grid-cols-3 grid-rows-2 gap-1 overflow-hidden rounded-2xl sm:aspect-[16/9]">
      <Tile image={images[0]} title={title} onOpen={() => open(0)} className="col-span-2 row-span-2 h-full rounded-none" />
      <Tile image={images[1]} title={title} onOpen={() => open(1)} className="h-full rounded-none" />
      <Tile image={images[2]} title={title} onOpen={() => open(2)} className="h-full rounded-none">
        {rest > 0 && <MoreBadge count={rest} />}
      </Tile>
    </div>
  );
}

/** Many pictures: two columns (three when wide), the first few, then all of them. */
function Gallery({ images, title, open }: LayoutProps) {
  const [all, setAll] = useState(false);
  const shown = all ? images : images.slice(0, GALLERY_PREVIEW);
  return (
    <div className="@container">
      <div className="grid grid-cols-2 gap-2 @xl:grid-cols-3">
        {shown.map((image, i) => (
          <Tile key={`${image.src}-${i}`} image={image} title={title} onOpen={() => open(i)} className="aspect-[4/3]" />
        ))}
      </div>
      {images.length > GALLERY_PREVIEW && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          aria-expanded={all}
          className="mt-2 w-full rounded-lg border border-border-soft py-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
          data-export-skip=""
        >
          {all ? "Show fewer" : `Show all ${images.length} images`}
        </button>
      )}
    </div>
  );
}

/** Each picture beside its name and a line about it (places to explore, species...). */
function List({ images, title, open }: LayoutProps) {
  return (
    <ul className="divide-y divide-border-soft">
      {images.map((image, i) => {
        const name = image.name ?? image.caption;
        const text = image.name ? (image.text ?? image.caption) : image.text;
        return (
          <li key={`${image.src}-${i}`} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
            <Tile image={image} title={title} onOpen={() => open(i)} className="size-20 shrink-0 sm:size-24" />
            <div className="min-w-0 pt-0.5">
              {name && <p className="text-sm leading-snug font-semibold text-foreground">{name}</p>}
              {text && <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground"><RichText text={text} /></p>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** Every picture's caption and credit, folded under a layout of tiles (the tiles
 *  carry neither; their open licences require the credit to be shown). */
function Credits({ images }: { images: WikimediaImage[] }) {
  const credited = images.filter((image) => image.caption || creditOf(image));
  if (!credited.length) return null;
  return (
    <details className="group/credits mt-1.5 text-xs text-muted-foreground" data-export-skip="">
      <summary
        className={cn(
          "w-fit cursor-pointer list-none rounded hover:text-foreground",
          "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none [&::-webkit-details-marker]:hidden",
        )}
      >
        Image credits
        <ChevronRight className="ml-0.5 inline size-3 transition-transform group-open/credits:rotate-90" aria-hidden="true" />
      </summary>
      <ol className="mt-1.5 list-decimal space-y-1 pl-5">
        {credited.map((image, i) => (
          <li key={`${image.src}-${i}`}>
            {image.caption && <span className="text-foreground">{image.caption}. </span>}
            <Credit image={image} className="inline" />
          </li>
        ))}
      </ol>
    </details>
  );
}

/**
 * The opened picture, alone and whole, fitted to the screen whatever its shape,
 * with its caption and credit; ← → (or the arrows, or a swipe) move through the
 * block's pictures. A Wikimedia picture is shown sharper (largerImage) when the
 * file has a larger size; otherwise the chat's copy.
 */
function Viewer({
  images,
  index,
  onIndex,
  onClose,
  title,
}: {
  images: WikimediaImage[];
  index: number | null;
  onIndex: (index: number) => void;
  onClose: () => void;
  title?: string;
}) {
  const image = index === null ? null : images[index];
  // The sharper copy, until it fails to load (keyed by the picture, so each new one tries again).
  const [failedLarger, setFailedLarger] = useState<string | null>(null);
  const touch = useRef<number | null>(null);
  const count = images.length;
  const go = (delta: number) => {
    if (index !== null && count > 1) onIndex((index + delta + count) % count);
  };
  const larger = image ? largerImage(image.src) : null;
  const src = image ? imageAddress(larger && failedLarger !== larger ? larger : image.src) : "";
  const nav =
    "absolute top-1/2 grid size-10 -translate-y-1/2 place-items-center rounded-full bg-black/50 text-white " +
    "backdrop-blur-sm hover:bg-black/70 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none";
  return (
    <Dialog open={image !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className={cn(
          "flex h-[92dvh] w-[min(96vw,1400px)] max-w-none flex-col gap-0 overflow-hidden border-0 bg-black p-0 text-white",
          "sm:max-w-none [&>[data-slot=dialog-close]]:text-white",
        )}
        onKeyDown={(e) => {
          if (e.key === "ArrowRight") go(1);
          else if (e.key === "ArrowLeft") go(-1);
          else return;
          e.preventDefault();
        }}
      >
        {image && index !== null && (
          <>
            <div
              className="relative flex min-h-0 flex-1 items-center justify-center p-3 sm:p-6"
              onTouchStart={(e) => {
                touch.current = e.touches[0].clientX;
              }}
              onTouchEnd={(e) => {
                const start = touch.current;
                touch.current = null;
                if (start === null) return;
                const dx = e.changedTouches[0].clientX - start;
                if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1);
              }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element -- a remote, credited image shown as is */}
              <img
                key={src}
                src={src}
                alt={altOf(image, title)}
                referrerPolicy="no-referrer"
                crossOrigin="anonymous"
                onError={() => larger && setFailedLarger(larger)}
                className="max-h-full max-w-full rounded-md object-contain"
              />
              {count > 1 && (
                <>
                  <button type="button" aria-label="Previous image" onClick={() => go(-1)} className={cn(nav, "left-3")}>
                    <ChevronLeft className="size-5" />
                  </button>
                  <button type="button" aria-label="Next image" onClick={() => go(1)} className={cn(nav, "right-3")}>
                    <ChevronRight className="size-5" />
                  </button>
                </>
              )}
            </div>
            <div className="shrink-0 border-t border-white/10 px-4 py-3 pr-12 sm:px-6">
              <DialogTitle className="text-sm font-medium text-white">
                {image.name ?? image.caption ?? altOf(image, title)}
                {count > 1 && (
                  <span className="ml-2 font-normal text-white/60 tabular-nums">
                    {index + 1} of {count}
                  </span>
                )}
              </DialogTitle>
              <DialogDescription asChild>
                <div className="mt-0.5 text-white/70">
                  {image.name && image.text && <p className="text-[13px]"><RichText text={image.text} linkClassName="text-inherit" /></p>}
                  <Credit image={image} className="text-white/60 [&_a]:decoration-white/30 [&_a:hover]:text-white" />
                </div>
              </DialogDescription>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** One picture shown whole (never cropped), with its caption and credit; it opens in the viewer. */
function Single({ image, title, open }: { image: WikimediaImage; title?: string; open: () => void }) {
  const { attempt, failed, onError } = useRetried();
  return (
    <figure className="flex min-w-0 flex-col items-center gap-2">
      {failed ? (
        <div className="flex h-40 w-full flex-col items-center justify-center gap-1.5 rounded-lg border border-border text-xs text-muted-foreground">
          <ImageOff className="size-5" />
          The image couldn&apos;t be loaded from {sourceOf(image)}.
        </div>
      ) : (
        <button
          type="button"
          onClick={open}
          aria-label={`Open image: ${altOf(image, title)}`}
          className="rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- a remote, credited image shown as is */}
          <img
            key={attempt}
            src={imageAddress(image.src)}
            alt={altOf(image, title)}
            loading="lazy"
            referrerPolicy="no-referrer"
            crossOrigin="anonymous"
            onError={onError}
            // The whole image, never cropped; the white backing is for transparent diagrams.
            className="block h-auto max-h-[480px] w-auto max-w-full rounded-lg bg-white object-contain"
          />
        </button>
      )}
      {(image.caption || creditOf(image)) && (
        <figcaption className="max-w-prose text-center text-[13px] leading-snug">
          {image.caption && <span className="block text-foreground">{image.caption}</span>}
          <Credit image={image} />
        </figcaption>
      )}
    </figure>
  );
}

/**
 * Real images found with the agent's search_images tool (the schema accepts
 * only Wikimedia's image hosts and web image tokens the server signed), laid
 * out by how many there are and the block's `layout` hint
 * (lib/visuals/image-layout.ts): one whole picture; two or three side by side;
 * a scrolling row; a large picture with two beside it; a gallery; or a list of
 * pictures with their names. Any picture opens alone in the viewer. Wikimedia
 * images carry the credit their open licence requires and load straight from
 * Wikimedia; web images are credited to their site and load through the
 * image proxy.
 */
export function ImageVisual({ data }: { data: ImageData }) {
  const [opened, setOpened] = useState<number | null>(null);
  const { images, title } = data;
  const layout = imageLayout(images.length, data.layout, images.every((image) => !!image.text?.trim()));
  const props = { images, title, open: setOpened };
  return (
    <div className="font-sans">
      {layout === "single" && <Single image={images[0]} title={title} open={() => setOpened(0)} />}
      {(layout === "pair" || layout === "trio") && <Side {...props} />}
      {layout === "row" && <Row {...props} />}
      {layout === "hero" && <Hero {...props} />}
      {layout === "gallery" && <Gallery {...props} />}
      {layout === "list" && <List {...props} />}
      {layout !== "single" && <Credits images={images} />}
      <Viewer images={images} index={opened} onIndex={setOpened} onClose={() => setOpened(null)} title={title} />
    </div>
  );
}
