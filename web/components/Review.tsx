"use client";
import { motion } from "motion/react";
import { useMemo } from "react";
import type { Report, Status } from "@/lib/api";
import { parseReview } from "@/lib/review";
import GoldChart from "./GoldChart";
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
  D: Report;
  status: Status | null;
  open: (t: number, until?: number) => void;
  analyze: () => void;
  settings: () => void;
};

export default function Review({ D, status, open, analyze, settings }: Props) {
  const me = D.players[D.player];
  const ai = status?.ai;
  const review = useMemo(() => (ai?.state === "ready" && ai.text ? parseReview(ai.text) : null), [ai?.state, ai?.text]);
  const share = Math.round(((me.kills + me.assists) * 100) / Math.max(1, D.score[0]));
  const tiles = [
    ["Убил / умер / помог", <span key="k">{[me.kills, me.deaths, me.assists].join(" / ")}</span>],
    ["Ценность", <CountUp key="n" value={me.net_worth} />],
    ["Урон по героям", <CountUp key="d" value={me.hero_damage} />],
    ["Участие в убийствах", <CountUp key="s" value={share} suffix="%" />],
  ] as const;

  return (
    <motion.div variants={stagger} initial="hidden" animate="shown" className="grid gap-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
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

      <div className="grid items-start gap-4 xl:grid-cols-[1.35fr_1fr]">
        <div className="grid min-w-0 gap-4">
        <motion.section variants={item} className="card p-5">
          <h2 className="mb-3 font-semibold">Преимущество по золоту</h2>
          <GoldChart D={D} open={open} marks={review?.moments.map((m) => m.from)} />
          {review?.paragraphs[0] && (
            <p className="mt-4 border-t border-line pt-4 text-[18px] leading-relaxed">
              <Timed text={review.paragraphs[0]} open={open} />
            </p>
          )}
        </motion.section>
          {review && review.paragraphs.length > 1 && (
            <motion.section variants={item} className="card grid gap-3 p-5">
              <h2 className="font-semibold">Как прошла игра</h2>
              {review.paragraphs.slice(1).map((p) => (
                <p key={p} className="max-w-[72ch]">
                  <Timed text={p} open={open} />
                </p>
              ))}
            </motion.section>
          )}
        </div>

        <div className="grid min-w-0 gap-4">
        {review ? (
          <motion.section variants={item} className="card p-5">
            <h2 className="mb-1 font-semibold">Что пересмотреть</h2>
            <motion.div variants={stagger}>
              {review.moments.map((m) => (
                <motion.article variants={item} key={m.range} className="moment border-t border-line py-3 first:border-0">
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
                  <p className="text-[15px] text-dim">{m.text}</p>
                </motion.article>
              ))}
              {!review.moments.length && <p className="py-3 text-dim">В разборе нет эпизодов с таймингами.</p>}
            </motion.div>
            {ai?.failed && <p className="mt-2 text-[13px] text-bad">Новый разбор не получился, это прежний.</p>}
            <button
              id="redo"
              type="button"
              className="time mt-2 text-[13px]"
              onClick={() => confirm("Разобрать игру заново? Текст заменится, это один запрос из лимитов ChatGPT.") && analyze()}
            >
              Разобрать заново
            </button>
          </motion.section>
        ) : (
          <motion.section variants={item} className="card p-5" aria-live="polite">
            <h2 className="mb-2 font-semibold">Разбор с ChatGPT</h2>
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
                <button className="btn btn-primary" onClick={status?.device.state === "ready" ? analyze : settings}>
                  {status?.device.state === "ready" ? "Разобрать игру" : "Подключить ChatGPT"}
                </button>
                <p className="mt-3 text-[13px] text-dim">
                  В Codex уйдут статистика и данные до четырёх эпизодов. Сам повтор останется на сервере.
                </p>
              </>
            )}
          </motion.section>
        )}
          {review?.exercise && (
            <motion.section variants={item} className="card border-transparent bg-[linear-gradient(140deg,var(--accent-soft),transparent_70%)] p-5 ring-1 ring-accent/40">
              <h2 className="mb-2 font-semibold text-accent">На следующую игру</h2>
              <p>
                <Timed text={review.exercise} open={open} />
              </p>
            </motion.section>
          )}
        </div>
      </div>

      {!review && D.swings.length > 0 && (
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
