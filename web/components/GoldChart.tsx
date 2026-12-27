"use client";
import { motion } from "motion/react";
import { useId, useState } from "react";
import type { Report } from "@/lib/api";
import { fmt, tm } from "@/lib/format";
import { fmtK } from "@/lib/matchup";

const W = 1000;
const H = 220;

type Props = {
  D: Report;
  marks?: number[];
  /** Legend label for the accent mark dots (shown only when marks is non-empty). */
  marksLabel?: string;
  /** Optional custom minute-by-minute advantage array (e.g. player vs direct opponent). */
  series?: number[];
  /** Label shown in tooltip when hovering. */
  seriesLabel?: string;
  open: (t: number) => void;
};

/** Net worth advantage chart with clear axes, death markers on the curve and click-to-replay. */
export default function GoldChart({ D, marks = [], marksLabel, series, seriesLabel, open }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const id = useId().replaceAll(":", "");
  const data = series && series.length ? series : D.lead;

  if (!data.length) return <p className="text-dim">Для этого матча нет поминутных данных о золоте.</p>;

  const rawPeak = Math.max(1000, ...data.map(Math.abs));
  // Round peak nicely for clean Y-axis labels.
  const step = rawPeak > 15000 ? 5000 : rawPeak > 6000 ? 2000 : 1000;
  const peak = Math.ceil(rawPeak / step) * step;

  const x = (t: number) => (W * Math.min(Math.max(0, t), D.duration)) / Math.max(1, D.duration);
  const y = (v: number) => H / 2 - (v * (H / 2 - 14)) / peak;
  const at = (t: number) => {
    const clamped = Math.min(Math.max(0, t), D.duration);
    const mf = clamped / 60;
    const i0 = Math.min(data.length - 1, Math.floor(mf));
    const i1 = Math.min(data.length - 1, i0 + 1);
    const frac = mf - i0;
    return data[i0] + (data[i1] - data[i0]) * frac;
  };

  const line = data.map((v, i) => `${x(i * 60)},${y(v)}`).join(" L") + ` L${W},${y(data.at(-1) ?? 0)}`;
  const area = `M0,${H / 2} L${line} L${W},${H / 2} Z`;

  const timeOf = (e: React.PointerEvent | React.MouseEvent) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.min(D.duration, Math.max(0, ((e.clientX - r.left) / r.width) * D.duration));
  };

  const myDeaths = D.players[D.player].dead;
  const hoveredDeath = hover !== null ? myDeaths.find(([t]) => Math.abs(t - hover) < 35) : undefined;

  // Minute ticks every 10 minutes (or 5 for short games), skipping ticks too close to the end label.
  const tickStep = D.duration > 1800 ? 600 : 300;
  const xTicks: number[] = [];
  for (let t = 0; t <= D.duration; t += tickStep) {
    if (t > 0 && D.duration - t < D.duration * 0.12) continue;
    xTicks.push(t);
  }

  return (
    <div>
      <div className="flex gap-2">
        {/* Y-axis labels */}
        <div className="flex h-[220px] w-11 shrink-0 flex-col justify-between py-1 text-right font-mono text-[11px] text-dim">
          <span className="text-good">+{fmtK(peak)}</span>
          <span>0</span>
          <span className="text-bad">−{fmtK(peak)}</span>
        </div>

        {/* Plot area */}
        <div className="min-w-0 flex-1">
          <div
            className="chart relative h-[220px] cursor-crosshair select-none"
            role="button"
            tabIndex={0}
            aria-label="График разницы золота, клик открывает повтор"
            onPointerMove={(e) => setHover(timeOf(e))}
            onPointerLeave={() => setHover(null)}
            onClick={(e) => open(timeOf(e))}
            onKeyDown={(e) => e.key === "Enter" && open(marks[0] ?? 0)}
          >
            <motion.svg
              key={D.id + (series ? "-vs" : "-team")}
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="none"
              className="absolute inset-0 h-full w-full"
              initial={{ clipPath: "inset(0 100% 0 0)" }}
              animate={{ clipPath: "inset(0 0% 0 0)" }}
              transition={{ duration: 0.8, ease: [0.3, 0.6, 0.2, 1] }}
            >
              <defs>
                {(["good", "bad"] as const).map((side) => (
                  <linearGradient
                    key={side}
                    id={id + side}
                    gradientUnits="userSpaceOnUse"
                    x1="0"
                    x2="0"
                    y1={side === "good" ? 0 : H}
                    y2={H / 2}
                  >
                    <stop offset="0" style={{ stopColor: `var(--${side})`, stopOpacity: 0.45 }} />
                    <stop offset="1" style={{ stopColor: `var(--${side})`, stopOpacity: 0.05 }} />
                  </linearGradient>
                ))}
                <clipPath id={id + "up"}>
                  <rect width={W} height={H / 2} />
                </clipPath>
                <clipPath id={id + "down"}>
                  <rect y={H / 2} width={W} height={H / 2} />
                </clipPath>
              </defs>

              {/* Subtle gridlines */}
              <line x1="0" x2={W} y1={14} y2={14} stroke="var(--line)" strokeDasharray="4 6" opacity="0.5" vectorEffect="non-scaling-stroke" />
              <line x1="0" x2={W} y1={H - 14} y2={H - 14} stroke="var(--line)" strokeDasharray="4 6" opacity="0.5" vectorEffect="non-scaling-stroke" />
              <line x1="0" x2={W} y1={H / 2} y2={H / 2} stroke="var(--line)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />

              {(["good", "bad"] as const).map((side) => (
                <path
                  key={side}
                  d={area}
                  clipPath={`url(#${id}${side === "good" ? "up" : "down"})`}
                  fill={`url(#${id}${side})`}
                />
              ))}
              {(["good", "bad"] as const).map((side) => (
                <path
                  key={side}
                  d={"M" + line}
                  clipPath={`url(#${id}${side === "good" ? "up" : "down"})`}
                  fill="none"
                  stroke={`var(--${side})`}
                  strokeWidth="2.5"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                />
              ))}
            </motion.svg>

            {/* Player death dots directly on the curve (clear, clickable, with title) */}
            {myDeaths.map(([t, killer]) => {
              const val = at(t);
              return (
                <button
                  key={t}
                  type="button"
                  title={`${tm(t)} · Ты погиб от ${killer} (клик откроет повтор)`}
                  aria-label={`${tm(t)} Ты погиб от ${killer}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    open(Math.max(0, t - 5));
                  }}
                  className="absolute -mt-[6px] -ml-[6px] h-3 w-3 rounded-full border-2 border-card bg-bad shadow transition-transform hover:scale-150"
                  style={{ left: `${(x(t) / W) * 100}%`, top: `${(y(val) / H) * 100}%` }}
                />
              );
            })}

            {/* Review highlight marks if passed */}
            {marks.map((t, i) => (
              <motion.i
                key={t}
                initial={{ scale: 0 }}
                animate={{ scale: 1 }}
                transition={{ delay: 0.4 + i * 0.08, type: "spring", stiffness: 420, damping: 18 }}
                className="pointer-events-none absolute -mt-[7px] -ml-[7px] h-3.5 w-3.5 rounded-full border-2 border-card bg-accent"
                style={{ left: `${(x(t) / W) * 100}%`, top: `${(y(at(t)) / H) * 100}%` }}
              />
            ))}

            {/* Hover crosshair + informative tooltip */}
            {hover !== null && (
              <>
                <i
                  className="pointer-events-none absolute top-0 bottom-0 w-px bg-ink/40"
                  style={{ left: `${(x(hover) / W) * 100}%` }}
                />
                <div
                  className="pointer-events-none absolute top-2 z-10 rounded-xl border border-line bg-card/95 px-3 py-1.5 text-[12px] whitespace-nowrap shadow-(--shadow)"
                  style={{
                    left: `${(x(hover) / W) * 100}%`,
                    transform: `translateX(${hover > D.duration / 2 ? "calc(-100% - 10px)" : "10px"})`,
                  }}
                >
                  <div className="flex items-center gap-2">
                    <b className="font-mono">{tm(hover)}</b>
                    <span className={"font-bold " + (at(hover) >= 0 ? "text-good" : "text-bad")}>
                      {(at(hover) >= 0 ? "+" : "−") + fmt(Math.abs(at(hover)))} золота
                    </span>
                  </div>
                  {seriesLabel && <div className="text-[11px] text-dim">{seriesLabel}</div>}
                  {hoveredDeath && (
                    <div className="mt-0.5 font-semibold text-bad">
                      Смерть в {tm(hoveredDeath[0])} от {hoveredDeath[1]}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>

          {/* X-axis minute labels */}
          <div className="relative mt-1.5 h-4 font-mono text-[11px] text-dim">
            {xTicks.map((t) => (
              <span
                key={t}
                className="absolute -translate-x-1/2 first:translate-x-0"
                style={{ left: `${(x(t) / W) * 100}%` }}
              >
                {tm(t)}
              </span>
            ))}
            <span className="absolute right-0">{tm(D.duration)}</span>
          </div>
        </div>
      </div>

      {/* Explicit legend */}
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-dim">
        <span className="flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-full border border-card bg-bad" />
          Красные точки на линии: твои смерти (клик откроет повтор)
        </span>
        {marks.length > 0 && (
          <span className="flex items-center gap-1.5">
            <i className="h-2.5 w-2.5 rounded-full border border-card bg-accent" />
            {marksLabel ?? "Синие точки: этапы из разбора"}
          </span>
        )}
        <span>Клик в любое место графика открывает эту минуту</span>
      </div>
    </div>
  );
}
