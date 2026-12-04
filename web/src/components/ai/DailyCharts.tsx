import { ChevronRightIcon } from "lucide-react";
import { useState } from "react";

import type { Change, Day } from "@/api/ai";
import { shortDay, usd } from "@/lib/ai";

/** The three ways a call ends, in the dataviz palette's fixed order (index.css, --viz-*). */
const SERIES = [
  { key: "answered", label: "Answered", color: "var(--viz-answered)" },
  { key: "failed", label: "Failed", color: "var(--viz-failed)" },
  { key: "not_sent", label: "Not sent", color: "var(--viz-not-sent)" },
] as const;

type SeriesKey = (typeof SERIES)[number]["key"];

const WIDTH = 640;
const HEIGHT = 150;
const LEFT = 36;
const BOTTOM = 18;
const TOP = 6;
const GAP = 2;
const RADIUS = 4;

/** A round top for an axis: 1, 2 or 5 times a power of ten, at or above the largest value. */
function niceMax(value: number): number {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 5, 10].find((factor) => factor * power >= value) ?? 10;
  return step * power;
}

/** A bar whose free end is rounded and whose baseline end is square. */
function topRounded(x: number, y: number, width: number, height: number): string {
  const r = Math.min(RADIUS, width / 2, height);
  return [
    `M${x},${y + height}`,
    `V${y + r}`,
    `Q${x},${y} ${x + r},${y}`,
    `H${x + width - r}`,
    `Q${x + width},${y} ${x + width},${y + r}`,
    `V${y + height}`,
    "Z",
  ].join(" ");
}

/** A series' key: a small square, the shape of the bars it names. */
function Swatch({ color }: { color: string }) {
  return <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-[3px]" style={{ background: color }} />;
}

interface Bar {
  day: string;
  parts: { key: string; label: string; color: string; value: number }[];
  total: number;
  text: string;
  // A setting of the task changed that day: marked, to read the bars beside it.
  changed?: boolean;
}

/** An instant as the day it fell on here, as the API names days ("2026-12-02"). */
function localDay(instant: string): string {
  const date = new Date(instant);
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/** Bars over days, one axis, a tooltip on each bar's hover or focus. */
function BarChart({ title, bars, format }: { title: string; bars: Bar[]; format: (n: number) => string }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const top = niceMax(Math.max(0, ...bars.map((bar) => bar.total)));
  const plotWidth = WIDTH - LEFT;
  const plotHeight = HEIGHT - TOP - BOTTOM;
  const band = plotWidth / Math.max(1, bars.length);
  const barWidth = Math.min(24, band - GAP);
  const y = (value: number) => TOP + plotHeight - (value / top) * plotHeight;
  const ticks = [0, top / 2, top];
  const labelled = new Set([0, Math.floor((bars.length - 1) / 2), bars.length - 1]);
  const shown = hovered === null ? null : bars[hovered];

  return (
    <figure className="relative flex flex-col gap-2">
      <figcaption className="text-sm font-medium">{title}</figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="h-auto w-full" role="img" aria-label={title}>
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={LEFT} x2={WIDTH} y1={y(tick)} y2={y(tick)} stroke="var(--border)" strokeWidth={1} />
            <text
              x={LEFT - 4}
              y={y(tick)}
              textAnchor="end"
              dominantBaseline="middle"
              className="fill-muted-foreground text-[10px]"
            >
              {format(tick)}
            </text>
          </g>
        ))}
        {bars.map((bar, index) => {
          const x = LEFT + index * band + (band - barWidth) / 2;
          let base = 0;
          const drawn = bar.parts.filter((part) => part.value > 0);
          return (
            <g key={bar.day}>
              {bar.changed && (
                <line
                  x1={x + barWidth / 2}
                  x2={x + barWidth / 2}
                  y1={TOP}
                  y2={TOP + plotHeight}
                  stroke="var(--muted-foreground)"
                  strokeWidth={1}
                  opacity={0.6}
                />
              )}
              {drawn.map((part, partIndex) => {
                const bottom = y(base);
                base += part.value;
                const height = Math.max(0, bottom - y(base) - (partIndex > 0 ? GAP : 0));
                const topY = bottom - height - (partIndex > 0 ? GAP : 0);
                const last = partIndex === drawn.length - 1;
                return last ? (
                  <path key={part.key} d={topRounded(x, topY, barWidth, height)} fill={part.color} />
                ) : (
                  <rect key={part.key} x={x} y={topY} width={barWidth} height={height} fill={part.color} />
                );
              })}
              {/* The last day's label ends at its bar, so the edge of the chart does not cut it. */}
              {labelled.has(index) && (
                <text
                  x={index > 0 && index === bars.length - 1 ? x + barWidth : x + barWidth / 2}
                  y={HEIGHT - 4}
                  textAnchor={index > 0 && index === bars.length - 1 ? "end" : "middle"}
                  className="fill-muted-foreground text-[10px]"
                >
                  {shortDay(bar.day)}
                </text>
              )}
              {/* The hit target: the whole band, taller and wider than the bar. */}
              <rect
                x={LEFT + index * band}
                y={TOP}
                width={band}
                height={plotHeight}
                fill="transparent"
                tabIndex={0}
                aria-label={`${shortDay(bar.day)}: ${bar.text}`}
                onPointerEnter={() => setHovered(index)}
                onPointerLeave={() => setHovered(null)}
                onFocus={() => setHovered(index)}
                onBlur={() => setHovered(null)}
              />
            </g>
          );
        })}
      </svg>
      {shown && hovered !== null && (
        <div
          role="tooltip"
          className="pointer-events-none absolute top-7 z-10 flex -translate-x-1/2 flex-col gap-0.5 rounded-lg border bg-popover px-2.5 py-1.5 text-xs whitespace-nowrap text-popover-foreground shadow-md"
          style={{ left: `${((LEFT + (hovered + 0.5) * band) / WIDTH) * 100}%` }}
        >
          <div className="font-medium">{shortDay(shown.day)}</div>
          {shown.changed && <div className="text-muted-foreground">Settings changed this day</div>}
          {shown.parts.map((part) => (
            <div key={part.key} className="flex items-center gap-1.5">
              <Swatch color={part.color} />
              <span className="font-semibold tabular-nums">{format(part.value)}</span>
              {shown.parts.length > 1 && <span className="text-muted-foreground">{part.label}</span>}
            </div>
          ))}
        </div>
      )}
    </figure>
  );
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
      <BarChart title="Cost a day" bars={costs} format={(n) => (n === 0 ? "0" : `$${n.toFixed(n < 1 ? 2 : 0)}`)} />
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
