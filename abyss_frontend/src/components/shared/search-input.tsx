"use client";

import { Search, X } from "lucide-react";

import { Input } from "@/components/ui";
import { cn } from "@/lib/utils";

interface SearchInputProps {
  value: string;
  onChange: (value: string) => void;
  /** Names the field for screen readers, and is the placeholder unless one is given. */
  label: string;
  placeholder?: string;
  className?: string;
  inputClassName?: string;
}

/**
 * A search box: a search icon, and a clear button once something is typed.
 * Escape clears it (and, when already empty, leaves the field).
 */
export function SearchInput({ value, onChange, label, placeholder, className, inputClassName }: SearchInputProps) {
  return (
    <div className={cn("relative", className)}>
      <Search
        className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <Input
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          if (value) {
            event.preventDefault();
            onChange("");
          } else {
            event.currentTarget.blur();
          }
        }}
        placeholder={placeholder ?? label}
        aria-label={label}
        // The clear button replaces the browser's own.
        className={cn("pr-8 pl-9 [&::-webkit-search-cancel-button]:hidden", inputClassName)}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="absolute top-1/2 right-1.5 flex size-6 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <X className="size-3.5" aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
