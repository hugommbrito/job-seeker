/** How much of a limit is used, as a bar and in words. Past 80% it turns to the warning color. */
export function Meter({ label, used, of, unit = "" }: { label: string; used: number; of: number; unit?: string }) {
  const share = of > 0 ? Math.min(1, used / of) : 1;
  return (
    <div className="flex flex-col gap-1 text-sm">
      <div className="flex justify-between gap-2">
        <span>{label}</span>
        <span className="tabular-nums text-muted-foreground">
          {unit}
          {used} of {unit}
          {of}
        </span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={of}
        aria-valuenow={used}
        className="h-1.5 w-full overflow-hidden rounded bg-muted"
      >
        <div
          className={share >= 0.8 ? "h-full bg-destructive" : "h-full bg-primary"}
          style={{ width: `${share * 100}%` }}
        />
      </div>
    </div>
  );
}
