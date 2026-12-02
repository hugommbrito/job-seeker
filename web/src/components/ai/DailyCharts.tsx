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

function LineKey({ color }: { color: string }) {
  return <span aria-hidden className="inline-block h-0.5 w-3 rounded" style={{ background: color }} />;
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
    <figure className="relative flex flex-col gap-1">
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
              {labelled.has(index) && (
                <text
                  x={x + barWidth / 2}
                  y={HEIGHT - 4}
                  textAnchor="middle"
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
          className="pointer-events-none absolute top-6 z-10 -translate-x-1/2 rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow"
          style={{ left: `${((LEFT + (hovered + 0.5) * band) / WIDTH) * 100}%` }}
        >
          <div className="font-medium">{shortDay(shown.day)}</div>
          {shown.changed && <div className="text-muted-foreground">Settings changed this day</div>}
          {shown.parts.map((part) => (
            <div key={part.key} className="flex items-center gap-1.5">
              <LineKey color={part.color} />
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
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <ul className="flex flex-wrap gap-3 text-xs text-muted-foreground" aria-label="Legend">
          {SERIES.map((series) => (
            <li key={series.key} className="flex items-center gap-1.5">
              <LineKey color={series.color} />
              {series.label}
            </li>
          ))}
        </ul>
        <BarChart title="Calls a day" bars={calls} format={(n) => String(Math.round(n))} />
      </div>
      <BarChart title="Cost a day" bars={costs} format={(n) => (n === 0 ? "0" : `$${n.toFixed(n < 1 ? 2 : 0)}`)} />
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">Show the days as a table</summary>
        <table className="mt-2 w-full text-left text-xs tabular-nums">
          <thead>
            <tr className="text-muted-foreground">
              <th className="py-1 font-normal">Day</th>
              {SERIES.map((series) => (
                <th key={series.key} className="py-1 text-right font-normal">
                  {series.label}
                </th>
              ))}
              <th className="py-1 text-right font-normal">Cost</th>
              <th className="py-1 text-right font-normal">Settings</th>
            </tr>
          </thead>
          <tbody>
            {days.map((day) => (
              <tr key={day.day} className="border-t">
                <td className="py-1">{shortDay(day.day)}</td>
                {SERIES.map((series) => (
                  <td key={series.key} className="py-1 text-right">
                    {day[series.key as SeriesKey]}
                  </td>
                ))}
                <td className="py-1 text-right">{usd(day.cost_usd)}</td>
                <td className="py-1 text-right">{changed.has(day.day) ? "changed" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
