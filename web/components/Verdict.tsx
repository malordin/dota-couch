"use client";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { request, type Report } from "@/lib/api";
import { portrait } from "@/lib/format";
import { CATEGORIES, deathChips, rate, type AloneMap, type Rating } from "@/lib/verdict";
import { item, stagger } from "./Review";
import { Img, TimeButton } from "./ui";

function Hero({
  r,
  title,
  tone,
  reasons,
  open,
}: {
  r: Rating;
  title: string;
  tone: "good" | "bad";
  reasons: string[];
  open: (t: number) => void;
}) {
  const [showAllChips, setShowAllChips] = useState(false);
  useEffect(() => setShowAllChips(false), [r.slot]);
  const chips = tone === "bad" && r.deathFlag ? deathChips(r.empty, r.alone) : [];
  const hasEmpty = chips.some((c) => c.empty);
  const hasAlone = chips.some((c) => c.alone);
  const mixed = hasEmpty && hasAlone;
  const visibleChips = showAllChips ? chips : chips.slice(0, 5);
  const hiddenCount = chips.length - visibleChips.length;
  return (
    <motion.article
      variants={item}
      id={"verdict-" + tone}
      className={"card relative min-w-0 overflow-hidden p-5 " + (tone === "good" ? "ring-1 ring-good/50" : "ring-1 ring-bad/50")}
    >
      <div
        className="pointer-events-none absolute inset-0"
        style={{ background: `linear-gradient(135deg, color-mix(in srgb, var(--${tone}) 16%, transparent), transparent 65%)` }}
      />
      <div className="relative min-w-0">
        <h3 className={"text-[13px] font-bold uppercase " + (tone === "good" ? "text-good" : "text-bad")}>{title}</h3>
        <div className="my-3 flex items-center gap-3">
          <Img src={portrait(r.p.unit)} className="h-16 w-28 shrink-0 rounded-xl object-cover shadow-(--shadow)" />
          <div className="min-w-0">
            <b className="block truncate text-2xl leading-tight">{r.p.hero + (r.p.me ? " (ты)" : "")}</b>
            <span className="text-[14px] text-dim">
              {r.p.kills} / {r.p.deaths} / {r.p.assists} · {r.score} очков
            </span>
          </div>
        </div>
        <ul className="grid gap-1 text-[15px]">
          {reasons.map((text) => (
            <li key={text} className="flex min-w-0 gap-2 [overflow-wrap:anywhere]">
              <span className={tone === "good" ? "text-good" : "text-bad"}>{tone === "good" ? "+" : "−"}</span>
              <span>{text}</span>
            </li>
          ))}
          {!reasons.length && <li className="text-dim">Явных {tone === "good" ? "сильных" : "слабых"} мест по цифрам нет.</li>}
        </ul>
        {chips.length > 0 && (
          <div className="mt-3 border-t border-line/70 pt-3">
            <div className="mb-1.5 text-[12px] text-dim">
              {mixed ? "Впустую и один против 2+:" : hasEmpty ? "Впустую:" : "Один против 2+:"}
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {visibleChips.map((c) => (
                <span
                  key={c.t}
                  title={
                    c.empty && c.alone
                      ? "Умер первым впустую и один против 2+"
                      : c.empty
                        ? "Умер первым и впустую: враги никого не потеряли"
                        : "Один против 2+, своих рядом не было"
                  }
                  className={
                    "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-[12px] " +
                    (c.empty && c.alone ? "bg-bad/15 ring-1 ring-bad/30" : "bg-raised")
                  }
                >
                  <TimeButton t={c.t} open={open} />
                  {mixed && (
                    <span className={"font-sans text-[10px] " + (c.empty && c.alone ? "text-bad" : "text-dim")}>
                      {c.empty && c.alone ? "впустую · 1v2+" : c.empty ? "впустую" : "1v2+"}
                    </span>
                  )}
                </span>
              ))}
              {hiddenCount > 0 && (
                <button className="time px-1.5 py-0.5 text-[12px]" onClick={() => setShowAllChips(true)}>
                  Ещё {hiddenCount}
                </button>
              )}
              {showAllChips && chips.length > 5 && (
                <button className="time px-1.5 py-0.5 text-[12px]" onClick={() => setShowAllChips(false)}>
                  Свернуть
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </motion.article>
  );
}

export default function Verdict({ k, D, open }: { k: string; D: Report; open: (t: number) => void }) {
  const [ally, setAlly] = useState(true);
  const [alone, setAlone] = useState<AloneMap | null>(null);
  useEffect(() => {
    let stale = false;
    setAlone(null);
    request<AloneMap | null>("/alone?key=" + encodeURIComponent(k))
      .then((data) => !stale && setAlone(data))
      .catch(() => !stale && setAlone(null));
    return () => {
      stale = true;
    };
  }, [k]);

  if (!D.parsed)
    return (
      <p className="card p-5 text-dim">
        OpenDota ещё разбирает этот матч: без вардов, станов и смертей судить нечестно. Обычно это несколько минут, потом
        обнови страницу.
      </p>
    );

  const list = rate(D, ally, alone);
  const best = list[0];
  const worst = list.at(-1)!;
  const won = ally === D.won;
  const mine = list.findIndex((r) => r.p.me);
  // Bars share one scale, so their lengths compare between players.
  const scale = Math.max(...list.map((r) => r.parts.reduce((a, b) => a + b, 0)), 1);

  return (
    <motion.div key={String(ally)} variants={stagger} initial="hidden" animate="shown" className="grid gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1 rounded-2xl border border-line bg-side p-1">
          {[true, false].map((side) => (
            <button
              key={String(side)}
              aria-pressed={ally === side}
              className={"rounded-xl px-4 py-1.5 text-[14px] font-semibold " + (ally === side ? "bg-raised" : "text-dim")}
              onClick={() => setAlly(side)}
            >
              {side ? "Твоя команда" : "Враги"}
            </button>
          ))}
        </div>
        {ally && mine >= 0 && (
          <span className="text-[14px] text-dim">
            Ты на <b className="text-ink">{mine + 1}-м</b> месте из {list.length} по вкладу
          </span>
        )}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Hero
          r={best}
          tone="good"
          title={won ? (ally ? "Выиграл вам игру" : "Выиграл им игру") : "Тащил до конца"}
          reasons={best.good}
          open={open}
        />
        {/* "Threw the game" is only said when there is something concrete to show. */}
        <Hero
          r={worst}
          tone="bad"
          title={won ? "Помогал меньше всех" : worst.bad.length ? "Заруинил" : "Меньше всех по цифрам"}
          reasons={worst.bad}
          open={open}
        />
      </div>
      {worst.score > 80 && (
        <p className="card p-4 text-[14px] text-dim">
          Разрыв небольшой: явного виновника по цифрам нет, последнее место здесь условное.
        </p>
      )}

      <motion.section variants={item} className="card p-5">
        <h2 className="mb-3 font-semibold">Из чего сложились очки</h2>
        <div className="grid gap-3 sm:gap-2.5">
          {list.map((r) => {
            const shownPenalties = r.penalties.filter(([, points]) => Math.round(points) !== 0);
            return (
              <div
                key={r.slot}
                className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-1 sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:items-center"
              >
                <Img src={portrait(r.p.unit)} className="h-8 w-14 rounded-md object-cover" />
                <div className="min-w-0">
                  <div className="flex items-center justify-between gap-2 text-[13px]">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span className={"truncate " + (r.p.me ? "font-bold" : "")}>{r.p.hero}</span>
                      {r.p.me && (
                        <span className="shrink-0 rounded bg-accent/20 px-1 py-0.5 text-[10px] font-bold text-accent">ТЫ</span>
                      )}
                      <span className="shrink-0 font-normal text-dim">· {r.role === "core" ? "кор" : "саппорт"}</span>
                    </div>
                    <b className="shrink-0 text-[16px] sm:hidden">{r.score}</b>
                  </div>
                  <div className="mt-1 flex h-3 gap-0.5 overflow-hidden rounded-full bg-raised">
                    {r.parts.map((points, i) =>
                      points > 0 ? (
                        <motion.i
                          key={CATEGORIES[i].id}
                          title={`${CATEGORIES[i].name}: ${Math.round(points)}`}
                          initial={{ width: 0 }}
                          animate={{ width: (100 * points) / scale + "%" }}
                          transition={{ duration: 0.6, ease: [0.2, 0.8, 0.2, 1] }}
                          style={{ background: CATEGORIES[i].color }}
                        />
                      ) : null,
                    )}
                  </div>
                </div>
                <div
                  className={
                    shownPenalties.length
                      ? "col-span-2 flex flex-wrap gap-x-3 gap-y-0.5 sm:col-span-1 sm:block sm:text-right"
                      : "hidden sm:block sm:text-right"
                  }
                >
                  <b className="hidden text-[18px] sm:block">{r.score}</b>
                  {shownPenalties.map(([what, points]) => (
                    <div key={what} className={"text-[12px] whitespace-nowrap " + (points > 0 ? "text-bad" : "text-good")}>
                      {points > 0 ? "−" : "+"}
                      {Math.abs(Math.round(points))} за {what}
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3 text-[13px] text-dim">
          {CATEGORIES.map((c) => (
            <span key={c.id} className="flex items-center gap-1.5">
              <i className="h-2.5 w-2.5 rounded-full" style={{ background: c.color }} />
              {c.name}
            </span>
          ))}
        </div>
        <details className="mt-3 text-[13px] text-dim">
          <summary className="w-fit select-none hover:text-ink">Как считаются очки</summary>
          <p className="mt-2 max-w-[75ch]">
            Средний игрок команды набирает около 100. Больше всего весит то, что делал в драках. С кора спрашивают урон,
            фарм и постройки, с саппорта варды; в «Лечении и танке» принятый урон делится на число жизней, чтобы смерти не
            давали очки. Минус за лишние смерти (для кора дороже), за пустые смерти без потерь у врагов, за неподходящие
            предметы и за добивание без урона. Это подсчёт по цифрам: колы и замысел он не видит.
          </p>
        </details>
      </motion.section>
    </motion.div>
  );
}
