"use client";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { request, type Report } from "@/lib/api";
import { dateOf, portrait, render, tm } from "@/lib/format";
import { Icon, Img } from "./ui";

export const TABS = [
  ["analysis", "Разбор"],
  ["mistakes", "Ошибки"],
  ["verdict", "Тащил / руинил"],
  ["watch", "Повтор"],
  ["why", "Экономика"],
  ["blame", "Игроки"],
  ["advice", "Советы в игре"],
] as const;
export type View = (typeof TABS)[number][0];

type Props = {
  D: Report;
  view: View;
  tab: (v: View) => void;
  ask: () => void;
  other?: boolean;
  hasAdvice?: boolean;
  /** The chat is open beside the page: the button for it would only take room from the tabs. */
  asked?: boolean;
  remove: () => void;
};

export default function MatchHeader({ D, view, tab, ask, other, hasAdvice, asked, remove }: Props) {
  const me = D.players[D.player];
  // Decoding the animated render costs frames, the replay map needs them more.
  const still = useReducedMotion() || view === "watch";
  // Valve's renders don't start at the same height: the server says where this one's head is.
  const [top, setTop] = useState(0);
  useEffect(() => {
    let stale = false;
    setTop(0);
    request<{ top: number }>("/art?unit=" + me.unit)
      .then((r) => !stale && setTop(r.top))
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [me.unit]);
  const lift = { transform: `translateY(-${Math.max(3, (top - 0.02) * 100)}%)` };
  // On a phone the tabs scroll: the chosen one is brought into sight.
  const tabs = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const row = tabs.current;
    const chosen = row?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (row && chosen) row.scrollLeft = chosen.offsetLeft - (row.clientWidth - chosen.offsetWidth) / 2;
  }, [view, D.id]);
  return (
    <header className="relative mb-4">
      {/* Valve's animated 3D render of the hero, faded into the page. */}
      {/* The render is a square with the head near its top: start at the page edge and barely shift it. */}
      <div
        aria-hidden="true"
        className={"hero-art pointer-events-none absolute -top-5 right-0 -z-10 hidden h-[215px] w-[460px] overflow-hidden " + (asked ? "2xl:block" : "md:block")}
      >
        <motion.div key={me.unit} initial={{ opacity: 0, x: 40 }} animate={{ opacity: 0.85, x: 0 }} transition={{ duration: 0.8 }}>
          {still ? (
            <img alt="" className="h-auto w-full" style={lift} src={render(me.unit, "png")} />
          ) : (
            <video
              key={me.unit}
              className="h-auto w-full"
              style={lift}
              autoPlay
              loop
              muted
              playsInline
              poster={render(me.unit, "png")}
              src={render(me.unit, "webm")}
            />
          )}
        </motion.div>
      </div>

      <motion.div
        key={D.id + me.unit}
        className="flex items-center gap-4"
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
      >
        <Img
          src={portrait(me.unit)}
          className="h-[58px] w-[104px] shrink-0 rounded-2xl object-cover shadow-(--shadow) sm:h-[84px] sm:w-[150px]"
        />
        <div className="min-w-0">
          <h1 id="title" className="text-2xl leading-tight font-extrabold tracking-tight sm:text-4xl">
            {me.hero}
          </h1>
          <div id="metrics" className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px]">
            <span
              className={
                "rounded-full px-2.5 py-0.5 font-semibold " +
                (D.won ? "bg-good/15 text-good" : "bg-bad/15 text-bad")
              }
            >
              {D.won ? "Победа" : "Поражение"} {D.score.join(":")}
            </span>
            <span className="text-dim">
              {tm(D.duration)} · {dateOf(D.start)}
            </span>
            <a
              className="text-dim underline decoration-line underline-offset-4 transition-colors hover:text-ink"
              href={"https://www.opendota.com/matches/" + D.id}
              target="_blank"
              rel="noopener"
            >
              № {D.id}
            </a>
            {other && <span className="rounded-full bg-accent-soft px-2.5 py-0.5 font-semibold text-accent">Чужой герой</span>}
            {/* Apart from the match number: a thumb aiming at one must not hit the other. */}
            <button id="remove" type="button" className="ml-3 text-dim transition-colors hover:text-bad" onClick={remove}>
              Удалить
            </button>
          </div>
        </div>
      </motion.div>

      <div className="mt-4 flex items-center justify-between gap-3">
      <div
        ref={tabs}
        role="tablist"
        className="relative flex w-fit max-w-full gap-1 overflow-x-auto rounded-2xl border border-line bg-side/80 p-1 backdrop-blur max-lg:[scrollbar-width:none] lg:[scrollbar-width:thin]"
      >
        {TABS.filter(([id]) => id !== "advice" || hasAdvice).map(([id, name]) => (
          <button
            key={id}
            role="tab"
            id={"tab-" + id}
            aria-selected={view === id}
            onClick={() => tab(id)}
            className={
              "relative rounded-xl px-3.5 py-2 text-[14px] font-semibold whitespace-nowrap transition-colors sm:px-5 " +
              (view === id ? "text-ink" : "text-dim hover:text-ink")
            }
          >
            {view === id && (
              <motion.i
                layoutId="tab"
                transition={{ type: "spring", stiffness: 450, damping: 36 }}
                className="absolute inset-0 rounded-xl bg-raised shadow"
              />
            )}
            <span className="relative">{name}</span>
          </button>
        ))}
      </div>
        <button
          id="ask-top"
          className={"btn btn-primary hidden shrink-0 rounded-full " + (asked ? "" : "lg:inline-flex")}
          onClick={ask}
        >
          <Icon name="chat" /> Спросить тренера
        </button>
      </div>
    </header>
  );
}
