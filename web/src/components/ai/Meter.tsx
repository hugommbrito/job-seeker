import { cn } from "@/lib/utils";

/** How much of a limit is used, as a bar and in words. Past 80% it turns to the warning color;
 * the words stay, so the colour is never the only signal. */
export function Meter({ label, used, of, unit = "" }: { label: string; used: number; of: number; unit?: string }) {
  const share = of > 0 ? Math.min(1, used / of) : 1;
  return (
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="flex flex-wrap items-baseline gap-x-1.5 tabular-nums">
        <span className="font-heading text-2xl font-semibold tracking-tight">
          {unit}
          {used}
        </span>{" "}
        {/* The space keeps "3 of 10" one phrase when copied or read as text. */}
        <span className="text-sm text-muted-foreground">
          of {unit}
          {of}
        </span>
      </span>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={of}
        aria-valuenow={used}
        className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
      >
        <div
          className={cn("h-full rounded-full",share >= 0.8 ? "bg-warning" : "bg-primary")}
          style={{ width: `${share * 100}%` }}
        />
      </div>
    </div>
  );
}
