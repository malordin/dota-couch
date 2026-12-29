"use client";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { request, type KeyFight, type Report, type Status } from "@/lib/api";
import { parseReview } from "@/lib/review";
import GoldChart from "./GoldChart";
import KeyFights from "./KeyFights";
import { CountUp, Icon, TimeButton, Timed } from "./ui";

export const stagger = {
  hidden: {},
  shown: { transition: { staggerChildren: 0.06 } },
};
export const item = {
  hidden: { opacity: 0, y: 16 },
  shown: { opacity: 1, y: 0, transition: { duration: 0.4, ease: [0.2, 0.8, 0.2, 1] as const } },
};

type Props = {
  k: string;
  D: Report;
  status: Status | null;
  open: (t: number, until?: number) => void;
  analyze: () => void;
  settings: () => void;
};

export default function Review({ k, D, status, open, analyze, settings }: Props) {
  const [keyFights, setKeyFights] = useState<KeyFight[]>([]);
  useEffect(() => {
    let stale = false;
    setKeyFights([]);
    request<KeyFight[]>("/keyfights?key=" + encodeURIComponent(k))
      .then((list) => !stale && setKeyFights(list))
      .catch(() => !stale && setKeyFights([]));
    return () => {
      stale = true;
    };
  }, [k]);
  const me = D.players[D.player];
  const ai = status?.ai;
  const gemini = status?.provider === "gemini";
  const reviewReady = status?.review_ready ?? status?.device.state === "ready";
  const review = useMemo(() => (ai?.state === "ready" && ai.text ? parseReview(ai.text) : null), [ai?.state, ai?.text]);
  const share = Math.round(((me.kills + me.assists) * 100) / Math.max(1, D.score[0]));
  const tiles = [
    ["Убил / умер / помог", <span key="k">{[me.kills, me.deaths, me.assists].join(" / ")}</span>],
    ["Ценность", <CountUp key="n" value={me.net_worth} />],
    ["Урон по героям", <CountUp key="d" value={me.hero_damage} />],
    ["Участие в убийствах", <CountUp key="s" value={share} suffix="%" />],
  ] as const;

  const extra = review ? review.paragraphs.slice(1) : [];

  return (
    <motion.div variants={stagger} initial="hidden" animate="shown" className="@container grid max-w-[960px] grid-cols-[minmax(0,1fr)] gap-4">
      <div className="grid grid-cols-2 gap-3 @min-[640px]:grid-cols-4">
        {tiles.map(([name, value]) => (
          <motion.div variants={item} key={name} className="card px-4 py-3">
            <div className="text-[13px] text-dim">{name}</div>
            <div className="text-2xl font-bold tracking-tight">{value}</div>
          </motion.div>
        ))}
      </div>

      {!D.parsed && (
        <p id="unparsed" className="card flex items-center gap-3 p-4 text-[15px]">
          <span className="spinner" />
          OpenDota ещё разбирает этот матч: пока нет золота по минутам, смертей и эпизодов. Обычно это несколько минут,
          потом обнови страницу.
        </p>
      )}
      {ai?.stale && (
        <div className="card flex flex-wrap items-center gap-3 p-4 text-[15px]">
          <span className="min-w-0 flex-1">
            Разбор написан до того, как пришли подробные данные: в нём нет эпизодов и таймингов.
          </span>
          <button id="reanalyze" className="btn btn-primary" onClick={analyze}>
            Разобрать заново
          </button>
        </div>
      )}

      {review?.paragraphs[0] && (
        <motion.section
          variants={item}
          className="card border-l-4 p-5"
          style={{ borderLeftColor: D.won ? "var(--good)" : "var(--bad)" }}
        >
          <h2 className={"mb-2 font-semibold " + (D.won ? "text-good" : "text-bad")}>
            {D.won ? "Почему выиграли" : "Почему проиграли"}
          </h2>
          <p className="max-w-[74ch] text-[17px] leading-relaxed">
            <Timed text={review.paragraphs[0]} open={open} score={D.score} />
          </p>
        </motion.section>
      )}

      {review && review.lessons.length > 0 && (
        <motion.section
          id="lessons"
          variants={item}
          className="card border-transparent bg-[linear-gradient(140deg,var(--accent-soft),transparent_70%)] p-5 ring-1 ring-accent/40"
        >
          <h2 className="mb-2 font-semibold text-accent">Что выучить на следующую игру</h2>
          <ol className="grid max-w-[74ch] list-decimal gap-2 pl-5 leading-relaxed">
            {review.lessons.map((lesson, i) => (
              <li key={i}>
                <Timed text={lesson} open={open} score={D.score} />
              </li>
            ))}
          </ol>
        </motion.section>
      )}

      {review?.exercise && (
        <motion.section
          variants={item}
          className="card border-transparent bg-[linear-gradient(140deg,var(--accent-soft),transparent_70%)] p-5 ring-1 ring-accent/40"
        >
          <h2 className="mb-2 font-semibold text-accent">На следующую игру</h2>
          <p className="max-w-[74ch] leading-relaxed">
            <Timed text={review.exercise} open={open} score={D.score} />
          </p>
        </motion.section>
      )}

      {review ? (
        <motion.section variants={item} className="card p-5">
          <h2 className="mb-2 font-semibold">{review.topics.length ? "Разбор" : "Как шла игра"}</h2>
          {review.topics.map((topic, i) => (
            <article key={i} className="topic border-t border-line py-3 first-of-type:border-0">
              <h3 className="mb-1 font-bold">{topic.title}</h3>
              <p className="max-w-[74ch] text-[15px] leading-relaxed">
                <Timed text={topic.text} open={open} score={D.score} />
              </p>
            </article>
          ))}
          {extra.length > 0 && (
            <div className="mb-3 grid gap-2.5 border-b border-line pb-3">
              {extra.map((p, i) => (
                <p key={i} className="max-w-[74ch] text-[15px] leading-relaxed">
                  <Timed text={p} open={open} score={D.score} />
                </p>
              ))}
            </div>
          )}
          <motion.div variants={stagger}>
            {review.moments.map((m) => (
              <motion.article variants={item} key={m.range} className="moment border-t border-line py-3 first:border-0">
                {m.to - m.from > 90 ? (
                  <div className="mb-1 font-mono text-[14px] font-bold text-ink">{m.range}</div>
                ) : (
                  <button
                    className="group mb-1 flex items-center gap-2 font-bold text-accent"
                    onClick={() => open(m.from, m.to)}
                    aria-label={"Смотреть " + m.range}
                  >
                    <span className="grid h-7 w-7 place-items-center rounded-full bg-accent-soft transition-transform group-hover:scale-115">
                      <Icon name="play" size={13} fill />
                    </span>
                    {m.range}
                  </button>
                )}
                <p className="max-w-[74ch] text-[15px] leading-relaxed text-dim">
                  <Timed text={m.text} open={open} score={D.score} />
                </p>
              </motion.article>
            ))}
            {!review.moments.length && !extra.length && !review.topics.length && (
              <p className="py-3 text-dim">В разборе нет эпизодов с таймингами.</p>
            )}
          </motion.div>
          {ai?.failed && <p className="mt-2 text-[13px] text-bad">Новый разбор не получился, это прежний.</p>}
          <button
            id="redo"
            type="button"
            className="time mt-2 text-[13px]"
            onClick={() =>
              confirm(
                gemini
                  ? "Разобрать игру заново? Текст заменится, это один запрос из квоты Gemini."
                  : "Разобрать игру заново? Текст заменится, это один запрос из лимитов ChatGPT.",
              ) && analyze()
            }
          >
            Разобрать заново
          </button>
        </motion.section>
      ) : (
        <motion.section variants={item} className="card p-5" aria-live="polite">
          <h2 className="mb-2 font-semibold">{gemini ? "Разбор с Gemini" : "Разбор с ChatGPT"}</h2>
          {!ai ? (
            <div className="grid gap-2">
              <div className="skeleton h-4" />
              <div className="skeleton h-4 w-2/3" />
            </div>
          ) : ai.state === "running" || ai.state === "queued" ? (
            <p className="flex items-center gap-3">
              <span className="spinner" /> Разбираю игру. Страницу можно закрыть, результат сохранится.
            </p>
          ) : (
            <>
              <p className="mb-4 text-dim">
                {ai.text ||
                  "Где ты мог выйти из драки? Когда ещё можно было нажать защиту? Проверь ключевые моменты по повтору."}
              </p>
              <button className="btn btn-primary" onClick={reviewReady ? analyze : settings}>
                {reviewReady ? "Разобрать игру" : gemini ? "Подключить Gemini" : "Подключить ChatGPT"}
              </button>
              <p className="mt-3 text-[13px] text-dim">
                {gemini
                  ? "В Gemini уйдут статистика и данные до четырёх эпизодов. Сам повтор останется на сервере."
                  : "В Codex уйдут статистика и данные до четырёх эпизодов. Сам повтор останется на сервере."}
              </p>
            </>
          )}
        </motion.section>
      )}

      <KeyFights k={k} D={D} fights={keyFights} notes={review?.fights ?? []} open={open} />

      <motion.section variants={item} className="card p-5">
        <h2 className="mb-3 font-semibold">Преимущество по золоту</h2>
        <GoldChart
          D={D}
          open={open}
          marks={keyFights.length ? keyFights.map((f) => f.start) : review?.moments.map((m) => m.from)}
          marksLabel={keyFights.length ? "Синие точки: переломные файты" : "Синие точки: этапы из разбора"}
        />
      </motion.section>

      {/* Without fights or a review these times are the only way from here to the moments that mattered. */}
      {!review && !keyFights.length && D.swings.length > 0 && (
        <motion.section variants={item} className="card p-5">
          <h2 className="mb-2 font-semibold">Где потеряли золото</h2>
          <div className="flex flex-wrap gap-x-8 gap-y-2">
            {D.swings.map((s) => (
              <span key={s.minute}>
                <TimeButton t={60 * (s.minute - 2)} open={open} /> <b className="text-bad">−{s.lost.toLocaleString("ru-RU")}</b>
              </span>
            ))}
          </div>
        </motion.section>
      )}
    </motion.div>
  );
}
