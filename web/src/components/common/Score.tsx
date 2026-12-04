import { cn } from "@/lib/utils";

/**
 * A posting's score out of 100, written like a mark in the margin: the figure in ink, and under
 * it a bar that shows it out of 100 at a glance.
 */
export function ScoreFigure({ score, className }: { score: number; className?: string }) {
  const value = Math.round(score);
  return (
    <span
      aria-label={`Score ${value} out of 100`}
      className={cn("flex w-12 shrink-0 flex-col gap-2 pt-0.5", className)}
    >
      <span className="text-right font-heading text-2xl leading-none font-semibold text-primary tabular-nums">
        {value}
      </span>
      <span aria-hidden="true" className="h-1 overflow-hidden rounded-full bg-muted">
        <span
          className="block h-full rounded-full bg-primary"
          style={{ width: `${Math.min(100, Math.max(0, value))}%` }}
        />
      </span>
    </span>
  );
}
