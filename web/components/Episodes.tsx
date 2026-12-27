"use client";
import { memo, useEffect, useMemo, useState } from "react";
import type { Report } from "@/lib/api";
import { buildingName, episodes, outcome, type Episode } from "@/lib/episodes";
import { fmt, portrait, tm } from "@/lib/format";
import { Img } from "./ui";

const TONE = { good: "text-good", bad: "text-bad", dim: "text-dim" };
const MARK = { good: "bg-good", bad: "bg-bad", dim: "bg-dim" };
const FILTERS: [string, string, (e: Episode) => boolean][] = [
  ["all", "Все", () => true],
  ["died", "Где ты умер", (e) => e.died],
  ["lost", "Проигранные", (e) => e.lost.length > e.killed.length],
];

const signedK = (v: number) => {
  const abs = Math.abs(v);
  const num = abs >= 1000 ? (abs / 1000).toFixed(1).replace(".", ",") + "k" : fmt(abs);
  return (v > 0 ? "+" : "−") + num;
};
const when = (e: Episode) => tm(e.kind === "death" ? e.to - 1 : e.from);

function Heads({ D, slots, ally }: { D: Report; slots: number[]; ally: boolean }) {
  return slots.map((i, n) => (
    <Img
      key={n}
      src={portrait(D.players[i].unit)}
      alt={"погиб " + D.players[i].hero}
      className={"h-6 w-8 rounded object-cover ring-1 " + (i === D.player ? "ring-ink ring-2" : ally ? "ring-good" : "ring-bad")}
    />
  ));
}

type Props = { D: Report; time: number; open: (t: number, until?: number) => void };

/** One line to choose a fight plus a labeled timeline of the match. Memoized: `time` changes once a second. */
export default memo(function Episodes({ D, time, open }: Props) {
  const all = useMemo(() => episodes(D), [D]);
  const [menu, setMenu] = useState(false);
  const [filter, setFilter] = useState("all");
  const current = all.find((e) => time >= Math.min(e.from, e.open) - 1 && time <= Math.max(e.to, e.until) + 1);
  const previous = all.findLast((e) => e !== current && e.open < time);
  const next = all.find((e) => e !== current && e.open > time);
  const list = all.filter(FILTERS.find(([id]) => id === filter)![2]);

  useEffect(() => {
    if (!menu) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setMenu(false);
    addEventListener("keydown", close);
    return () => removeEventListener("keydown", close);
  }, [menu]);

  const pick = (e: Episode) => {
    setMenu(false);
    open(e.open, e.until);
  };
  const arrow = (to: Episode | undefined, sign: string, name: string) => (
    <button className="btn h-11 w-11 shrink-0 px-0 text-[20px]" aria-label={name} disabled={!to} onClick={() => to && pick(to)}>
      {sign}
    </button>
  );
  const pct = (t: number) => (100 * Math.min(t, D.duration)) / D.duration;

  return (
    <section id="episodes" className="card relative mb-3 p-3" aria-label="Эпизоды матча">
      <div className="flex items-center gap-2">
        {arrow(previous, "‹", "Предыдущая драка")}
        <button
          id="fight"
          className="btn h-11 min-w-0 flex-1 justify-between gap-3 px-3 text-left"
          aria-expanded={menu}
          onClick={() => setMenu(!menu)}
        >
          <span className="flex min-w-0 items-center gap-2.5">
            <time className="font-mono text-[13px] text-dim">{current ? when(current) : tm(time)}</time>
            <b className={"truncate " + (current ? TONE[outcome(current).tone] : "")}>
              {current ? outcome(current).text : "Момент матча"}
            </b>
            {current?.died && current.kind === "fight" && (
              <span className="rounded-md bg-bad/15 px-1.5 py-0.5 text-[11px] font-semibold text-bad max-sm:hidden">
                ты умер
              </span>
            )}
            {current && current.gold !== 0 && (
              <span className={"font-mono text-[12px] max-md:hidden " + (current.gold > 0 ? "text-good" : "text-bad")}>
                {signedK(current.gold)}
              </span>
            )}
          </span>
          <span className="text-[13px] whitespace-nowrap text-dim">
            <span className="max-sm:hidden">все ({all.length}) </span>▾
          </span>
        </button>
        {arrow(next, "›", "Следующая драка")}
      </div>

      {/* Full-match timeline with legend */}
      <div
        id="line"
        className="relative mt-2 h-4 cursor-pointer"
        title="Клик по шкале открывает любую секунду матча"
        onClick={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          open(Math.round((D.duration * (e.clientX - box.left)) / box.width));
        }}
      >
        <i className="absolute inset-x-0 top-1/2 h-0.5 -translate-y-1/2 rounded bg-line" />
        {all.map((e) => (
          <button
            key={e.from + e.kind}
            tabIndex={-1}
            title={when(e) + " · " + outcome(e).text}
            aria-label={when(e) + " " + outcome(e).text}
            className={"absolute top-1 h-2 min-w-[6px] rounded-full " + MARK[outcome(e).tone]}
            style={{ left: pct(e.from) + "%", width: pct(e.to - e.from) + "%" }}
            onClick={(event) => {
              event.stopPropagation();
              pick(e);
            }}
          />
        ))}
        <i className="pointer-events-none absolute top-0 bottom-0 w-0.5 rounded bg-ink" style={{ left: pct(time) + "%" }} />
      </div>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-dim">
        <span>0:00</span>
        <span className="flex flex-wrap items-center gap-3 max-sm:order-last max-sm:w-full max-sm:justify-center">
          <span className="flex items-center gap-1"><i className="inline-block h-2 w-2 rounded-full bg-good" /> выиграли</span>
          <span className="flex items-center gap-1"><i className="inline-block h-2 w-2 rounded-full bg-bad" /> проиграли / твоя смерть</span>
          <span className="flex items-center gap-1"><i className="inline-block h-2 w-2 rounded-full bg-dim" /> размен</span>
        </span>
        <span>{tm(D.duration)}</span>
      </div>

      {menu && (
        <>
          <button className="fixed inset-0 z-20 cursor-default" aria-label="Закрыть список" onClick={() => setMenu(false)} />
          <div className="card absolute top-full right-0 left-0 z-30 mt-1 max-h-[60vh] overflow-auto p-2 shadow-(--shadow)">
            <div className="mb-1 flex flex-wrap gap-1">
              {FILTERS.map(([id, name]) => (
                <button
                  key={id}
                  aria-pressed={filter === id}
                  className={
                    "rounded-lg px-3 py-1.5 text-[13px] " +
                    (filter === id ? "bg-accent-soft font-semibold text-accent" : "text-dim hover:bg-raised")
                  }
                  onClick={() => setFilter(id)}
                >
                  {name}
                </button>
              ))}
            </div>
            {list.map((e) => (
              <button
                key={e.from + e.kind}
                data-fight
                aria-current={e === current || undefined}
                className={
                  "grid w-full grid-cols-[48px_1fr_auto] items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-raised " +
                  (e === current ? "bg-accent-soft" : "")
                }
                onClick={() => pick(e)}
              >
                <time className="font-mono text-[12px] text-dim">{when(e)}</time>
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-x-2">
                    <b className={TONE[outcome(e).tone]}>{outcome(e).text}</b>
                    {e.died && e.kind === "fight" && <span className="text-[12px] text-bad">ты умер</span>}
                  </span>
                  <span className="text-[12px] text-dim">
                    {[e.gold ? signedK(e.gold) + " золота" : "", buildingName(e.buildings)].filter(Boolean).join(" · ")}
                  </span>
                </span>
                <span className="flex items-center gap-2 max-sm:hidden" title="Погибшие: зелёная рамка свои, красная враги">
                  {e.lost.length > 0 && (
                    <span className="flex gap-0.5">
                      <Heads D={D} slots={e.lost} ally />
                    </span>
                  )}
                  {e.killed.length > 0 && (
                    <span className="flex gap-0.5">
                      <Heads D={D} slots={e.killed} ally={false} />
                    </span>
                  )}
                </span>
              </button>
            ))}
            {!list.length && <p className="px-2 py-3 text-[14px] text-dim">Таких эпизодов нет.</p>}
          </div>
        </>
      )}
    </section>
  );
});
