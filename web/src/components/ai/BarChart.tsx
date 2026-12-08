import { useEffect, useRef, useState } from "react";

import { shortDay } from "@/lib/ai";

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
export function Swatch({ color }: { color: string }) {
  return <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-[3px]" style={{ background: color }} />;
}

export interface Bar {
  day: string;
  parts: { key: string; label: string; color: string; value: number }[];
  total: number;
  text: string;
  // A setting of the task changed that day: marked, to read the bars beside it.
  changed?: boolean;
}

/** Bars over days (or hours), one axis, a tooltip on each bar's hover or focus. ``width`` and
 * ``height`` are the drawing's own units: a chart in a half-width card takes a smaller width, so
 * that its text keeps its size once scaled. ``labelOf`` names a bar on the axis and in its
 * tooltip; by default a bar is a day. */
export function BarChart({
  title,
  bars,
  format,
  width = 640,
  height: HEIGHT = 150,
  labelOf = shortDay,
  summary,
}: {
  title: string;
  bars: Bar[];
  format: (n: number) => string;
  width?: number;
  height?: number;
  labelOf?: (key: string) => string;
  // What the chart shows, in a sentence, for a screen reader: the bars alone say little.
  summary?: string;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  // Drawn at the width it is shown at, once known, so that its text stays 10px on a phone and
  // on a wide screen alike; ``width`` until then, and where nothing measures (tests).
  const figure = useRef<HTMLElement>(null);
  const [measured, setMeasured] = useState<number | null>(null);
  useEffect(() => {
    const element = figure.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setMeasured(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const WIDTH = measured ? Math.max(240, measured) : width;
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
    <figure ref={figure} className="relative flex flex-col gap-2">
      <figcaption className="text-sm font-medium">{title}</figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="h-auto w-full" role="img" aria-label={summary ? `${title}. ${summary}` : title}>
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
                  {labelOf(bar.day)}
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
                aria-label={`${labelOf(bar.day)}: ${bar.text}`}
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
          <div className="font-medium">{labelOf(shown.day)}</div>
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
