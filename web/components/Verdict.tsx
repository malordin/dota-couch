"use client";
import { motion } from "motion/react";
import { useState } from "react";
import type { Report } from "@/lib/api";
import { portrait } from "@/lib/format";
import { CATEGORIES, rate, type Rating } from "@/lib/verdict";
import { item, stagger } from "./Review";
import { Img } from "./ui";

function Hero({ r, title, tone, reasons }: { r: Rating; title: string; tone: "good" | "bad"; reasons: string[] }) {
  return (
    <motion.article
      variants={item}
      id={"verdict-" + tone}
      className={"card relative overflow-hidden p-5 " + (tone === "good" ? "ring-1 ring-good/50" : "ring-1 ring-bad/50")}
    >
      <div
        className="pointer-events-none absolute inset-0"
        style={{ background: `linear-gradient(135deg, color-mix(in srgb, var(--${tone}) 16%, transparent), transparent 65%)` }}
      />
      <div className="relative">
        <h3 className={"text-[13px] font-bold uppercase " + (tone === "good" ? "text-good" : "text-bad")}>{title}</h3>
        <div className="my-3 flex items-center gap-3">
          <Img src={portrait(r.p.unit)} className="h-16 w-28 rounded-xl object-cover shadow-(--shadow)" />
          <div className="min-w-0">
            <b className="block truncate text-2xl leading-tight">{r.p.hero + (r.p.me ? " (ты)" : "")}</b>
            <span className="text-[14px] text-dim">
              {r.p.kills} / {r.p.deaths} / {r.p.assists} · {r.score} очков
            </span>
          </div>
        </div>
        <ul className="grid gap-1 text-[15px]">
          {reasons.map((text) => (
            <li key={text} className="flex gap-2">
              <span className={tone === "good" ? "text-good" : "text-bad"}>{tone === "good" ? "+" : "−"}</span>
              {text}
            </li>
          ))}
          {!reasons.length && <li className="text-dim">Явных {tone === "good" ? "сильных" : "слабых"} мест по цифрам нет.</li>}
        </ul>
      </div>
    </motion.article>
  );
}

export default function Verdict({ D }: { D: Report }) {
  const [ally, setAlly] = useState(true);
  if (!D.parsed)
    return (
      <p className="card p-5 text-dim">
        OpenDota ещё разбирает этот матч: без вардов, станов и смертей судить нечестно. Обычно это несколько минут, потом
        обнови страницу.
      </p>
    );

  const list = rate(D, ally);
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
        />
        {/* "Threw the game" is only said when there is something concrete to show. */}
        <Hero
          r={worst}
          tone="bad"
          title={won ? "Помогал меньше всех" : worst.bad.length ? "Заруинил" : "Меньше всех по цифрам"}
          reasons={worst.bad}
        />
      </div>
      {worst.score > 80 && (
        <p className="card p-4 text-[14px] text-dim">
          Разрыв небольшой: явного виновника по цифрам нет, последнее место здесь условное.
        </p>
      )}

      <motion.section variants={item} className="card p-5">
        <h2 className="mb-3 font-semibold">Из чего сложились очки</h2>
        <div className="grid gap-2.5">
          {list.map((r) => (
            <div key={r.slot} className="grid grid-cols-[auto_1fr_auto] items-center gap-3">
              <Img src={portrait(r.p.unit)} className="h-8 w-14 rounded-md object-cover" />
              <div className="min-w-0">
                <div className={"truncate text-[13px] " + (r.p.me ? "font-bold" : "")}>
                  {r.p.hero} <span className="font-normal text-dim">· {r.role === "core" ? "кор" : "саппорт"}</span>
                </div>
                <div className="flex h-3 gap-0.5 overflow-hidden rounded-full bg-raised">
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
              <div className="text-right">
                <b className="text-[18px]">{r.score}</b>
                {r.penalties.map(([what, points]) => (
                  <div key={what} className={"text-[12px] whitespace-nowrap " + (points > 0 ? "text-bad" : "text-good")}>
                    {points > 0 ? "−" : "+"}
                    {Math.abs(Math.round(points))} за {what}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3 text-[13px] text-dim">
          {CATEGORIES.map((c) => (
            <span key={c.id} className="flex items-center gap-1.5">
              <i className="h-2.5 w-2.5 rounded-full" style={{ background: c.color }} />
              {c.name}
            </span>
          ))}
        </div>
        <p className="mt-3 max-w-[75ch] text-[13px] text-dim">
          Средний игрок команды набирает около 100. Больше всего весит то, что делал в драках. С кора спрашивают урон,
          фарм и постройки, с саппорта варды; смерть кора стоит дороже. Минус за предметы, которые не работают на герое
          против этого состава, и за добивание: убийств в драках много, а урона мало. Это подсчёт по цифрам: колы,
          позиции и старание он не видит.
        </p>
      </motion.section>
    </motion.div>
  );
}
