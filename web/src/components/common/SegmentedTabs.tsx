import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A row of views over one list ("Ranked", "Not judged yet"…), drawn as a segmented control.
 * Each option is a `tab` whose accessible name is exactly its label, counts included.
 */
export function SegmentedTabs<T extends string>({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label?: string;
  value: T;
  options: readonly { value: T; label: ReactNode }[];
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={label}
      className={cn("inline-flex w-fit max-w-full flex-wrap gap-1 rounded-lg bg-muted p-1", className)}
    >
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(option.value)}
            className={cn(
              "inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50",
              selected && "bg-card text-foreground shadow-xs dark:bg-background",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
