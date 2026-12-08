import { ChevronRightIcon } from "lucide-react";

import type { Change, Day } from "@/api/ai";
import { type Bar, BarChart, Swatch } from "@/components/ai/BarChart";
import { shortDay, usd } from "@/lib/ai";

/** The three ways a call ends, in the dataviz palette's fixed order (index.css, --viz-*). */
const SERIES = [
  { key: "answered", label: "Answered", color: "var(--viz-answered)" },
  { key: "failed", label: "Failed", color: "var(--viz-failed)" },
  { key: "not_sent", label: "Not sent", color: "var(--viz-not-sent)" },
] as const;

type SeriesKey = (typeof SERIES)[number]["key"];

/** An instant as the day it fell on here, as the API names days ("2026-12-02"). */
function localDay(instant: string): string {
  const date = new Date(instant);
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/** Calls a day by how they ended, and what each day cost: two charts, never two scales on one. */
export function DailyCharts({ days, changes = [] }: { days: Day[]; changes?: Change[] }) {
  const changed = new Set(changes.map((change) => localDay(change.changed_at)));
  const calls: Bar[] = days.map((day) => {
    const parts = SERIES.map((series) => ({ ...series, value: day[series.key as SeriesKey] }));
    return {
      day: day.day,
      parts,
      total: parts.reduce((sum, part) => sum + part.value, 0),
      text: parts.map((part) => `${part.value} ${part.label.toLowerCase()}`).join(", "),
      changed: changed.has(day.day),
    };
  });
  const costs: Bar[] = days.map((day) => {
    const value = Number(day.cost_usd);
    return {
      day: day.day,
      parts: [{ key: "cost", label: "Cost", color: "var(--viz-answered)", value }],
      total: value,
      text: usd(value),
      changed: changed.has(day.day),
    };
  });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
          {SERIES.map((series) => (
            <li key={series.key} className="flex items-center gap-1.5">
              <Swatch color={series.color} />
              {series.label}
            </li>
          ))}
        </ul>
        <BarChart title="Calls a day" bars={calls} format={(n) => String(Math.round(n))} />
      </div>
      <BarChart title="Cost a day" bars={costs} format={(n) => (n === 0 ? "0" : `$${Number.isInteger(n) ? n : n.toFixed(n < 1 ? 2 : 1)}`)} />
      {/* The same numbers as text: the bar colours are below 3:1, so the table is what can be read. */}
      <details className="group text-sm">
        <summary className="inline-flex w-fit list-none items-center gap-1.5 rounded-md font-medium text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
          <ChevronRightIcon className="size-4 group-open:rotate-90" aria-hidden="true" />
          Show the days as a table
        </summary>
        <div className="mt-3 overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-xs tabular-nums">
            <thead className="bg-muted/50 text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Day</th>
                {SERIES.map((series) => (
                  <th key={series.key} className="px-3 py-2 text-right font-medium">
                    {series.label}
                  </th>
                ))}
                <th className="px-3 py-2 text-right font-medium">Cost</th>
                <th className="px-3 py-2 text-right font-medium">Settings</th>
              </tr>
            </thead>
            <tbody>
              {days.map((day) => (
                <tr key={day.day} className="border-t">
                  <td className="px-3 py-1.5 whitespace-nowrap">{shortDay(day.day)}</td>
                  {SERIES.map((series) => (
                    <td key={series.key} className="px-3 py-1.5 text-right">
                      {day[series.key as SeriesKey]}
                    </td>
                  ))}
                  <td className="px-3 py-1.5 text-right whitespace-nowrap">{usd(day.cost_usd)}</td>
                  <td className="px-3 py-1.5 text-right text-muted-foreground">
                    {changed.has(day.day) ? "changed" : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
