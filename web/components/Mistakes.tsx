"use client";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { request, type MistakeItem, type MistakeSupport, type MistakesData } from "@/lib/api";
import { fmt, tm } from "@/lib/format";
import { parseReview } from "@/lib/review";
import FightReview, { useMatchChat, type ChatState } from "./FightReview";
import { Icon, Timed } from "./ui";

type Props = {
  k: string;
  review?: string;
  open: (t: number, until?: number) => void;
};

function MistakeCard({
  k,
  item,
  chat,
  open,
}: {
  k: string;
  item: MistakeItem;
  chat: ChatState | null;
  open: (t: number, until?: number) => void;
}) {
  const playFrom = item.from;
  const playUntil = item.range ? Math.min(item.until, item.from + 60) : item.until;
  const chatFrom = item.from;
  const chatTo = Math.max(chatFrom + 1, Math.min(item.until, chatFrom + 54));
  const timeText = item.range ? `${tm(item.from)}-${tm(item.until)}` : tm(item.t);

  return (
    <motion.article
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="card grid min-w-0 gap-3 border-l-4 border-l-bad p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          className="group flex shrink-0 items-center gap-2 font-mono text-[15px] font-bold text-accent"
          onClick={() => open(playFrom, playUntil)}
          aria-label={`Смотреть момент ${timeText}`}
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent-soft transition-transform group-hover:scale-110">
            <Icon name="play" size={13} fill />
          </span>
          {timeText}
        </button>
        <h3 className="min-w-0 text-[16px] leading-snug font-bold [overflow-wrap:anywhere]">{item.title}</h3>
      </div>

      {item.facts.length > 0 && (
        <ul className="grid gap-1 text-[14px] text-ink/90">
          {item.facts.map((f, i) => (
            <li key={i} className="min-w-0 [overflow-wrap:anywhere]">
              <Timed text={f} open={open} />
            </li>
          ))}
        </ul>
      )}

      {item.cost.length > 0 && (
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[13px]">
          <span className="font-semibold text-bad">Чего стоило:</span>
          <span className="min-w-0 text-dim [overflow-wrap:anywhere]">{item.cost.join(" · ")}</span>
        </div>
      )}

      <div className="grid gap-2 border-t border-line pt-3">
        <FightReview k={k} from={chatFrom} to={chatTo} open={open} label={item.is_fight ? "драку" : "момент"} subtle chat={chat} />
      </div>
    </motion.article>
  );
}

function MistakeSection({
  title,
  k,
  items,
  chat,
  open,
}: {
  title: string;
  k: string;
  items: MistakeItem[];
  chat: ChatState | null;
  open: (t: number, until?: number) => void;
}) {
  const [more, setMore] = useState(false);
  if (!items.length) return null;
  const top = items.slice(0, 5);
  const rest = items.slice(5);
  return (
    <section className="grid gap-3" aria-label={title}>
      <h2 className="text-lg font-bold tracking-tight">{title}</h2>
      {top.map((item, i) => (
        <MistakeCard key={`${item.t}-${i}`} k={k} item={item} chat={chat} open={open} />
      ))}
      {rest.length > 0 && (
        <div className="grid gap-3">
          <button
            type="button"
            className="btn w-fit text-[14px]"
            onClick={() => setMore((v) => !v)}
            aria-expanded={more}
          >
            {more ? "Скрыть мелкие" : `и ещё ${rest.length} помельче`}
          </button>
          {more &&
            rest.map((item, i) => (
              <MistakeCard key={`rest-${item.t}-${i}`} k={k} item={item} chat={chat} open={open} />
            ))}
        </div>
      )}
    </section>
  );
}

/** The ultimate, wards and saves of a support, with the observer wards drawn over the length of the game. */
function Support({ data, open }: { data: MistakeSupport; open: (t: number, until?: number) => void }) {
  const at = (t: number) => (Math.max(0, t) / Math.max(1, data.duration)) * 100 + "%";
  return (
    <section id="support" className="card grid gap-4 p-4 sm:p-5" aria-label="Саппорт">
      <h2 className="text-lg font-bold tracking-tight">Саппорт</h2>
      {Object.entries(data.lines)
        .filter(([, lines]) => lines.length)
        .map(([topic, lines]) => (
          <div key={topic} className="grid gap-1.5">
            <h3 className="text-[13px] font-bold text-dim uppercase">{topic}</h3>
            {topic === "Варды" && (
              <div className="relative h-4 overflow-hidden rounded-md bg-raised" title="Зелёное: поставил обсервер. Красное: долго без них.">
                {data.gaps.map(([from, to]) => (
                  <i key={from} className="absolute inset-y-0 bg-bad/35" style={{ left: at(from), width: `calc(${at(to)} - ${at(from)})` }} />
                ))}
                {data.observers.map((t, i) => (
                  <button
                    key={i}
                    type="button"
                    className="absolute inset-y-0 w-1.5 bg-good"
                    style={{ left: at(t) }}
                    onClick={() => open(Math.max(0, t))}
                    aria-label={"Обсервер на " + tm(Math.max(0, t))}
                  />
                ))}
              </div>
            )}
            {lines.map((line) => (
              <p key={line} className="text-[14px] [overflow-wrap:anywhere]">
                <Timed text={line} open={open} />
              </p>
            ))}
          </div>
        ))}
    </section>
  );
}

export default function Mistakes({ k, review, open }: Props) {
  const [data, setData] = useState<MistakesData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stale = false;
    setData(null);
    setError("");
    request<MistakesData>("/mistakes?key=" + encodeURIComponent(k))
      .then((res) => {
        if (!stale) setData(res);
      })
      .catch((e) => {
        if (!stale) setError((e as Error).message);
      });
    return () => {
      stale = true;
    };
  }, [k]);

  const told = useMemo(() => (review ? parseReview(review) : null), [review]);
  const notes = told?.mistakes ?? [];
  // The coach picks and explains the mistakes; what the rules found alone is only for a match without a review.
  const coached = notes.length > 0;
  const items = data?.available ? (data.items ?? []) : [];
  const chat = useMatchChat(k, !coached && items.length > 0);

  if (error) {
    return <section className="card p-5 text-[15px] text-bad">{error}</section>;
  }
  if (!data) {
    return (
      <div className="grid gap-3">
        <div className="skeleton h-[68px]" />
        <div className="skeleton h-[180px]" />
        <div className="skeleton h-[180px]" />
      </div>
    );
  }
  if (!data.available) {
    return (
      <section className="card p-5 text-[15px] text-dim">
        {data.reason || "Данные повтора для разбора ошибок пока недоступны."}
      </section>
    );
  }

  const macro = items.filter((it) => it.scope === "macro");
  const micro = items.filter((it) => it.scope !== "macro");
  const build = data.build ?? null;
  const habits = data.habits ?? [];

  return (
    <div id="mistakes" className="grid gap-5">
      {data.support && <Support data={data.support} open={open} />}
      {coached && told && (
        <>
          {told.lessons.length > 0 && (
            <section className="card p-4 sm:p-5">
              <h2 className="mb-2 font-semibold text-accent">Что выучить на следующую игру</h2>
              <ol className="grid list-decimal gap-2 pl-5 text-[15px] leading-relaxed">
                {told.lessons.map((lesson, i) => (
                  <li key={i}>
                    <Timed text={lesson} open={open} />
                  </li>
                ))}
              </ol>
            </section>
          )}
          <section className="grid gap-3" aria-label="Где ты ошибся и что было надо">
            <h2 className="text-lg font-bold tracking-tight">Где ты ошибся и что было надо</h2>
            {notes.map((n, i) => (
              <article key={`${n.t}-${i}`} className="card grid min-w-0 gap-2 border-l-4 border-l-bad p-4 sm:p-5">
                <button
                  type="button"
                  className="flex w-fit items-center gap-2 font-mono text-[15px] font-bold text-accent"
                  onClick={() => open(Math.max(0, n.t - 10), n.t + 3)}
                  aria-label={`Смотреть момент ${n.time}`}
                >
                  <span className="grid h-8 w-8 place-items-center rounded-full bg-accent-soft">
                    <Icon name="play" size={13} fill />
                  </span>
                  {n.time}
                </button>
                <p className="text-[14px] leading-relaxed [overflow-wrap:anywhere]">
                  <Timed text={n.text} open={open} />
                </p>
              </article>
            ))}
          </section>
        </>
      )}
      {!coached && !items.length && !build ? (
        <section className="card p-5 text-[15px]">
          <p className="font-semibold">Доказанных ошибок не нашлось</p>
          <p className="mt-1 text-[14px] text-dim">
            По повтору не было пропущенных сейвов и ульта, выходов вслепую в одиночку или явных провалов по решениям.
            Это не значит, что игра прошла идеально: только то, что явных провалов по данным нет.
          </p>
        </section>
      ) : (
        <>
          {!coached && (
            <p className="text-[14px] text-dim">
              Это только то, что нашлось по правилам. Нажми «Разобрать игру» на вкладке разбора: тренер объяснит ошибки и
              что делать вместо них.
            </p>
          )}
          {!coached && data.summary && (
            <section className="card p-4 sm:p-5">
              <p className="text-[16px] font-bold [overflow-wrap:anywhere]">
                <Timed text={data.summary} open={open} />
              </p>
            </section>
          )}

          {!coached && (
            <>
              <MistakeSection key={k + "-macro"} title="Решения (макро)" k={k} items={macro} chat={chat} open={open} />
              <MistakeSection key={k + "-micro"} title="Кнопки (микро)" k={k} items={micro} chat={chat} open={open} />
            </>
          )}

          {build && build.items.length > 0 && (
            <section className="card grid gap-2 p-4 sm:p-5">
              <h3 className="font-semibold">{build.title}</h3>
              <ul className="grid gap-1.5 text-[14px]">
                {build.items.map((it, i) => (
                  <li key={i} className="min-w-0 [overflow-wrap:anywhere]">
                    <span className="font-semibold">{it.name}</span>{" "}
                    <span className="text-dim">({fmt(it.cost)} золота)</span>
                    {it.why ? `: ${it.why}` : ""}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      {habits.length > 0 && (
        <section className="card grid gap-2.5 p-4 sm:p-5">
          <h3 className="font-semibold">Это у тебя повторяется</h3>
          <ul className="grid gap-2 text-[14px]">
            {habits.map((h) => (
              <li key={h.id} className="grid min-w-0 gap-0.5 rounded-xl bg-raised/60 px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold [overflow-wrap:anywhere]">{h.title}</span>
                  {h.repeated && (
                    <span className="rounded-full bg-bad/15 px-2 py-0.5 text-[12px] font-semibold text-bad">
                      повторилось в этой катке
                    </span>
                  )}
                </div>
                <span className="text-[13px] text-dim [overflow-wrap:anywhere]">{h.stat}</span>
                {h.remind && <span className="text-[13px] text-ink/85 [overflow-wrap:anywhere]">{h.remind}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
