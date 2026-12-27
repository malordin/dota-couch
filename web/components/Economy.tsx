"use client";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { request, type MatchDetails, type Report } from "@/lib/api";
import { fmt, portrait, tm } from "@/lib/format";
import { findOpponent, fmtK, fmtSignedK, itemIcon } from "@/lib/matchup";
import GoldChart from "./GoldChart";
import { item, stagger } from "./Review";
import { Img, TimeButton } from "./ui";

export default function Economy({ k, D, open }: { k: string; D: Report; open: (t: number) => void }) {
  const [details, setDetails] = useState<MatchDetails | null>(null);
  const [chartMode, setChartMode] = useState<"duel" | "team">("duel");

  useEffect(() => {
    let stale = false;
    request<MatchDetails>("/api/details?key=" + encodeURIComponent(k))
      .then((res) => !stale && setDetails(res))
      .catch(() => !stale && setDetails({ available: false }));
    return () => {
      stale = true;
    };
  }, [k]);

  const me = D.players[D.player];
  const oppSlot = useMemo(() => findOpponent(D, details), [D, details]);
  const opp = D.players[oppSlot];

  const myDetail = details?.available ? details.players?.[D.player] : undefined;
  const oppDetail = details?.available ? details.players?.[oppSlot] : undefined;

  const duelSeries = useMemo(() => {
    if (!myDetail?.networth_t.length || !oppDetail?.networth_t.length) return [];
    const len = Math.min(myDetail.networth_t.length, oppDetail.networth_t.length);
    return Array.from({ length: len }, (_, i) => myDetail.networth_t[i] - oppDetail.networth_t[i]);
  }, [myDetail, oppDetail]);

  const activeMode = chartMode === "duel" && duelSeries.length ? "duel" : "team";
  const nwDiff = me.net_worth - opp.net_worth;
  const gpmDiff = me.gold_per_min - opp.gold_per_min;

  const gr = myDetail?.gold_reasons;
  const totalIncome = gr ? Math.max(1, gr.creeps + gr.neutrals + gr.heroes + gr.buildings) : 0;

  const verdictLine = useMemo(() => {
    if (nwDiff >= 2000) {
      return `В конце твой нетворс на ${fmt(nwDiff)} больше, чем у ${opp.hero}. Главный вопрос: успел ли ты реализовать эти слоты в драках и по вышкам.`;
    }
    if (nwDiff <= -2000) {
      if (gr && gr.death_loss >= 1500) {
        return `Ты отстал от ${opp.hero} на ${fmt(Math.abs(nwDiff))} золота. Смерти забрали у тебя ${fmt(gr.death_loss)}, и пока ты мёртв, ты не фармишь: сначала умирай реже.`;
      }
      return `Ты отстал от ${opp.hero} на ${fmt(Math.abs(nwDiff))} золота (${me.gold_per_min} против ${opp.gold_per_min} GPM). Проверь на графике, на какой минуте он ушёл в отрыв.`;
    }
    return `По фарму ты шёл ровно с ${opp.hero} (${fmtSignedK(nwDiff)}). Исход игры решили не крипы, а ключевые драки и потерянные объекты ниже.`;
  }, [nwDiff, opp.hero, opp.gold_per_min, me.gold_per_min, gr]);

  const teamTowerDmg = D.players.filter((p) => p.ally).reduce((a, p) => a + p.tower_damage, 0);
  const enemyTowerDmg = D.players.filter((p) => !p.ally).reduce((a, p) => a + p.tower_damage, 0);
  const totalTowerDmg = Math.max(1, teamTowerDmg + enemyTowerDmg);

  return (
    <motion.div variants={stagger} initial="hidden" animate="shown" className="grid gap-4">
      {/* Row 1: 3 clear coaching KPI cards */}
      <div className="grid gap-3 md:grid-cols-3">
        <motion.article variants={item} className="card p-4">
          <div className="text-[12px] font-semibold tracking-wide text-dim uppercase">Твой нетворс в конце vs {opp.hero}</div>
          <div className="mt-2 flex items-baseline gap-2">
            <b className="text-2xl font-extrabold">{fmt(me.net_worth)}</b>
            <span className={"text-[14px] font-bold " + (nwDiff >= 0 ? "text-good" : "text-bad")}>
              {fmtSignedK(nwDiff)}
            </span>
          </div>
          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[13px] text-dim">
            <span>
              GPM: <b className="text-ink">{me.gold_per_min}</b>{" "}
              <span className={gpmDiff >= 0 ? "text-good" : "text-bad"}>
                ({gpmDiff >= 0 ? "+" : "−"}
                {Math.abs(gpmDiff)})
              </span>
            </span>
            <span>
              Крипы: <b className="text-ink">{me.last_hits}</b> vs {opp.last_hits}
            </span>
          </div>
        </motion.article>

        <motion.article variants={item} className="card p-4">
          <div className="text-[12px] font-semibold tracking-wide text-dim uppercase">Откуда золото и потери</div>
          {gr ? (
            <>
              <div className="mt-2.5 flex h-2.5 overflow-hidden rounded-full bg-raised">
                <i title={`Линия: ${fmt(gr.creeps)}`} style={{ width: `${(100 * gr.creeps) / totalIncome}%`, background: "#46d69a" }} />
                <i title={`Лес: ${fmt(gr.neutrals)}`} style={{ width: `${(100 * gr.neutrals) / totalIncome}%`, background: "#86a8ff" }} />
                <i title={`Фраги: ${fmt(gr.heroes)}`} style={{ width: `${(100 * gr.heroes) / totalIncome}%`, background: "#ff9a1f" }} />
                <i title={`Здания: ${fmt(gr.buildings)}`} style={{ width: `${(100 * gr.buildings) / totalIncome}%`, background: "#ff9fd8" }} />
              </div>
              <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-dim">
                <span>
                  <i className="mr-1 inline-block h-2 w-2 rounded-full bg-[#46d69a]" />
                  Линия {fmtK(gr.creeps)}
                </span>
                <span>
                  <i className="mr-1 inline-block h-2 w-2 rounded-full bg-[#86a8ff]" />
                  Лес {fmtK(gr.neutrals)}
                </span>
                <span>
                  <i className="mr-1 inline-block h-2 w-2 rounded-full bg-[#ff9a1f]" />
                  Фраги {fmtK(gr.heroes)}
                </span>
                <span>
                  <i className="mr-1 inline-block h-2 w-2 rounded-full bg-[#ff9fd8]" />
                  Здания {fmtK(gr.buildings)}
                </span>
              </div>
              <div className="mt-1.5 text-[13px]">
                <span className="font-semibold text-bad">−{fmt(gr.death_loss)} потеряно на смертях</span>
                {myDetail && myDetail.dead_s > 0 && (
                  <span className="text-dim"> · {Math.round(myDetail.dead_s / 60)} мин в таверне</span>
                )}
              </div>
            </>
          ) : (
            <div className="mt-2 text-[13px] text-dim">
              Смертей за игру: <b className="text-bad">{me.deaths}</b>. Подробная разбивка золота недоступна для этого матча.
            </div>
          )}
        </motion.article>

        <motion.article variants={item} className="card p-4">
          <div className="text-[12px] font-semibold tracking-wide text-dim uppercase">Вывод на следующую катку</div>
          <p className="mt-2 text-[13px] leading-relaxed text-ink">{verdictLine}</p>
        </motion.article>
      </div>

      {/* Row 2: Key item timings strip (YOU vs direct opponent) */}
      {myDetail && myDetail.timings.length > 0 && (
        <motion.section variants={item} className="card p-5">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold">Тайминги ключевых слотов</h2>
            <span className="text-[12px] text-dim">Клик по предмету откроет повтор на этой минуте</span>
          </div>

          <div className="grid gap-3">
            {[
              { label: `Ты (${me.hero})`, unit: me.unit, list: myDetail.timings, mine: true },
              ...(oppDetail?.timings.length ? [{ label: opp.hero, unit: opp.unit, list: oppDetail.timings, mine: false }] : []),
            ].map((row) => (
              <div key={row.label} className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <div className="flex items-center gap-2 sm:w-48 sm:shrink-0">
                  <Img src={portrait(row.unit)} className="h-6 w-10 shrink-0 rounded object-cover" />
                  <span className={"truncate text-[13px] font-semibold " + (row.mine ? "text-good" : "text-bad")}>
                    {row.label}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {row.list.map((it) => (
                    <button
                      key={it.key + it.time}
                      onClick={() => open(Math.max(0, it.time - 5))}
                      title={`${it.name} в ${tm(it.time)} (${fmt(it.cost)} золота)`}
                      className="flex items-center gap-1.5 rounded-xl border border-line bg-raised/70 px-2 py-1 text-left text-[12px] transition-colors hover:border-accent hover:bg-raised"
                    >
                      <Img src={itemIcon(it.key)} alt={it.name} className="h-5 w-7 shrink-0 rounded object-cover" />
                      <span className="font-medium">{it.name}</span>
                      <time className="shrink-0 font-mono text-[11px] font-semibold text-accent">{tm(it.time)}</time>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </motion.section>
      )}

      {/* Row 3: Clear gold chart with Duel / Team toggle */}
      <motion.section variants={item} className="card p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">
              {activeMode === "duel" ? `Заработанное золото: ты и ${opp.hero}` : "Преимущество команды по золоту"}
            </h2>
            <p className="text-[13px] text-dim">
              {activeMode === "duel"
                ? `Всё золото за игру, вместе с уже потраченным, поэтому не равно нетворсу. Зелёная зона: больше заработал ты, красная: ${opp.hero}.`
                : `Пик вашей команды: +${fmt(Math.max(0, ...D.lead))} золота.`}
            </p>
          </div>
          {duelSeries.length > 0 && (
            <div className="flex rounded-xl border border-line bg-side p-1 text-[13px]">
              <button
                aria-pressed={activeMode === "duel"}
                onClick={() => setChartMode("duel")}
                className={
                  "rounded-lg px-3 py-1 font-semibold " +
                  (activeMode === "duel" ? "bg-raised text-ink" : "text-dim hover:text-ink")
                }
              >
                Ты vs {opp.hero}
              </button>
              <button
                aria-pressed={activeMode === "team"}
                onClick={() => setChartMode("team")}
                className={
                  "rounded-lg px-3 py-1 font-semibold " +
                  (activeMode === "team" ? "bg-raised text-ink" : "text-dim hover:text-ink")
                }
              >
                Команда vs враги
              </button>
            </div>
          )}
        </div>

        <GoldChart
          D={D}
          open={open}
          series={activeMode === "duel" ? duelSeries : undefined}
          seriesLabel={activeMode === "duel" ? `Ты vs ${opp.hero}` : "Команда vs враги"}
        />
      </motion.section>

      {/* Row 4: Where the game broke (swings) + compact tower damage */}
      <div className="grid items-start gap-4 xl:grid-cols-[1.5fr_1fr]">
        <motion.section variants={item} className="card p-5">
          <h2 className="mb-1 font-semibold">{D.won ? "Где проседали по золоту" : "Где сломалась игра"}</h2>
          <p className="mb-3 text-[13px] text-dim">Самые дорогие просадки по золоту. Нажми «Смотреть», чтобы разобрать момент.</p>
          {D.swings.map((s) => {
            const myDeathInSwing = s.deaths.find(([, hero]) => hero === me.hero);
            return (
              <article key={s.minute} className="border-t border-line py-3 first-of-type:border-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="whitespace-nowrap font-mono text-[14px] font-bold">
                      {tm((s.minute - 2) * 60)}-{tm(s.minute * 60)}
                    </span>
                    <b className="whitespace-nowrap rounded-md bg-bad/15 px-2 py-0.5 text-[13px] text-bad">
                      −{fmt(s.lost)} золота
                    </b>
                    {myDeathInSwing && (
                      <span className="whitespace-nowrap rounded-md bg-bad/25 px-2 py-0.5 text-[11px] font-bold text-bad">
                        Ты погиб в {tm(myDeathInSwing[0])}
                      </span>
                    )}
                  </div>
                  <button
                    className="btn min-h-[32px] px-3 py-1 text-[13px]"
                    onClick={() => open(myDeathInSwing ? Math.max(0, myDeathInSwing[0] - 6) : 60 * (s.minute - 2))}
                  >
                    Смотреть
                  </button>
                </div>
                <p className="mt-1.5 text-[13px] text-dim">
                  {s.buildings.length > 0 ? `Потеряно построек: ${s.buildings.length} · ` : ""}
                  Смертей: {s.deaths.length}
                  {s.deaths.length > 0 && " ("}
                  {s.deaths.map(([t, hero], idx) => (
                    <span key={t + hero}>
                      {idx > 0 && ", "}
                      <TimeButton t={Math.max(0, t - 5)} open={open}>
                        {hero === me.hero ? "Ты" : hero} {tm(t)}
                      </TimeButton>
                    </span>
                  ))}
                  {s.deaths.length > 0 && ")"}
                </p>
              </article>
            );
          })}
          {!D.swings.length && <p className="text-[14px] text-dim">Крупных просадок по золоту не было.</p>}
        </motion.section>

        <motion.section variants={item} className="card p-5">
          <h2 className="font-semibold">Урон героев по зданиям</h2>
          <p className="mb-2 text-[12px] text-dim">То, что снесли крипы, сюда не входит.</p>
          <div className="flex justify-between text-xl font-bold">
            <span className="text-good">{fmt(teamTowerDmg)}</span>
            <span className="text-bad">{fmt(enemyTowerDmg)}</span>
          </div>
          <div className="my-2 h-2 overflow-hidden rounded-full bg-bad">
            <div className="h-full bg-good" style={{ width: `${(100 * teamTowerDmg) / totalTowerDmg}%` }} />
          </div>
          <div className="mb-3 flex justify-between text-[12px] text-dim">
            <span>Ваша команда</span>
            <span>Соперник</span>
          </div>
          <p className="text-[13px] text-dim">
            Твой вклад по вышкам: <b className="text-ink">{fmt(me.tower_damage)}</b> (
            {Math.round((100 * me.tower_damage) / Math.max(1, teamTowerDmg))}% от команды).
            {opp.tower_damage > me.tower_damage * 1.5
              ? ` У ${opp.hero} в ${Math.max(2, Math.round(opp.tower_damage / Math.max(1, me.tower_damage)))}× больше урона по зданиям.`
              : ""}
          </p>
        </motion.section>
      </div>
    </motion.div>
  );
}
