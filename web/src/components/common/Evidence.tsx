import type { ReactNode } from "react";

import type { Fill } from "@/lib/evidence";
import { cn } from "@/lib/utils";

/** The mark alone. It never stands without its word: `Evidence` puts the two together. */
export function EvidenceMark({ fill, className }: { fill: Fill; className?: string }) {
  return (
    <svg viewBox="0 0 12 12" className={cn("size-3 shrink-0", className)} aria-hidden="true">
      <circle
        cx="6"
        cy="6"
        r="4.75"
        fill={fill === "full" ? "currentColor" : "none"}
        stroke="currentColor"
        strokeWidth="1.5"
        strokeDasharray={fill === "unknown" ? "2.5 2" : undefined}
      />
      {fill === "half" && <path d="M6 1.25a4.75 4.75 0 0 0 0 9.5z" fill="currentColor" />}
    </svg>
  );
}

/** The mark and the word that says it. Evidence there is reads in ink; evidence missing, quieter. */
export function Evidence({ fill, className, children }: { fill: Fill; className?: string; children: ReactNode }) {
  const present = fill === "full" || fill === "half";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap",
        present ? "text-foreground" : "text-muted-foreground",
        className,
      )}
    >
      <EvidenceMark fill={fill} className={present ? "text-primary" : undefined} />
      {children}
    </span>
  );
}
