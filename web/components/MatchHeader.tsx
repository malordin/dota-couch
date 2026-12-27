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

type Box = [left: number, top: number, right: number, bottom: number];
const WHOLE: Box = [0, 0, 1, 1];
const ART_WIDTH = 300;
const ART_HEIGHT = 200;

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
  // Every hero stands somewhere else inside the square of its render: the server says where.
  const [box, setBox] = useState(WHOLE);
  useEffect(() => {
    let stale = false;
    setBox(WHOLE);
    // v=2: a browser may still hold the answer of the old shape for a day.
    request<{ box: Box }>("/art?v=2&unit=" + me.unit)
      .then((r) => !stale && r.box && setBox(r.box))
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [me.unit]);
  // The square is sized and placed so that the hero itself fills the corner: whole, centred, feet at the bottom.
  const [left, top, right, bottom] = box;
  const side = Math.min(ART_WIDTH / (right - left), ART_HEIGHT / (bottom - top));
  const place = {
    width: side,
    height: side,
    left: (ART_WIDTH - side * (left + right)) / 2,
    top: ART_HEIGHT - side * bottom,
  };
  const art = "absolute max-w-none";
  // On a phone the tabs scroll: the chosen one is brought into sight.
  const tabs = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const row = tabs.current;
    const chosen = row?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (row && chosen) row.scrollLeft = chosen.offsetLeft - (row.clientWidth - chosen.offsetWidth) / 2;
  }, [view, D.id]);
  return (
    <header className="@container relative mb-4">
      {/* Valve's animated 3D render of the hero, in the free corner right of the cards: only where there is one. */}
      <div
        aria-hidden="true"
        className="hero-art pointer-events-none absolute -top-3 right-0 -z-10 hidden h-[200px] w-[300px] @min-[1240px]:block"
      >
        <motion.div key={me.unit} initial={{ opacity: 0, x: 40 }} animate={{ opacity: 0.9, x: 0 }} transition={{ duration: 0.8 }}>
          {still ? (
            <img alt="" className={art} style={place} src={render(me.unit, "png")} />
          ) : (
            <video
              key={me.unit}
              className={art}
              style={place}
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
        className="flex max-w-[960px] items-center gap-4"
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
        <button
          id="ask-top"
          className={"btn btn-primary ml-auto hidden shrink-0 rounded-full " + (asked ? "" : "lg:inline-flex")}
          onClick={ask}
        >
          <Icon name="chat" /> Спросить тренера
        </button>
      </motion.div>

      <div
        ref={tabs}
        role="tablist"
        className="relative mt-4 flex w-fit max-w-full gap-1 overflow-x-auto rounded-2xl border border-line bg-side/80 p-1 backdrop-blur max-lg:[scrollbar-width:none] lg:[scrollbar-width:thin]"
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
    </header>
  );
}
