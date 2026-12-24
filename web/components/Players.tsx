"use client";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { request, type MatchDetails, type Player, type Report } from "@/lib/api";
import { fmt, portrait, tm } from "@/lib/format";
import { findOpponent, itemIcon, roleLabel } from "@/lib/matchup";
import { item, stagger } from "./Review";
import { Img, TimeButton } from "./ui";

type Props = {
  k: string;
  D: Report;
  open: (t: number) => void;
  review: (hero: string) => void;
};

function CompareBar({
  label,
  left,
  right,
  format = fmt,
  lowerIsBetter = false,
}: {
  label: string;
  left: number;
  right: number;
  format?: (n: number) => string;
  lowerIsBetter?: boolean;
}) {
  const max = Math.max(1, left, right);
  const leftBetter = lowerIsBetter ? left < right : left > right;
  const rightBetter = lowerIsBetter ? right < left : right > left;
  return (
    <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-[13px] sm:gap-3">
      <div className="flex items-center justify-end gap-2">
        <b className={leftBetter ? "text-good" : "text-ink"}>{format(left)}</b>
        <div className="h-2 w-12 overflow-hidden rounded-full bg-raised max-[419px]:hidden sm:w-32">
          <div
            className={"ml-auto h-full rounded-full " + (leftBetter ? "bg-good" : "bg-accent/60")}
            style={{ width: `${(100 * left) / max}%` }}
          />
        </div>
      </div>
      <span className="w-16 text-center text-[11px] font-semibold text-dim uppercase sm:w-20">{label}</span>
      <div className="flex items-center gap-2">
        <div className="h-2 w-12 overflow-hidden rounded-full bg-raised max-[419px]:hidden sm:w-32">
          <div
            className={"h-full rounded-full " + (rightBetter ? "bg-bad" : "bg-dim/50")}
            style={{ width: `${(100 * right) / max}%` }}
          />
        </div>
        <b className={rightBetter ? "text-bad" : "text-ink"}>{format(right)}</b>
      </div>
    </div>
  );
}

function ItemStrip({
  items,
  shard,
  scepter,
  nowrap = false,
}: {
  items?: { key: string; name: string }[];
  shard?: boolean;
  scepter?: boolean;
  nowrap?: boolean;
}) {
  if (!items?.length) return <span className="text-[12px] text-dim">-</span>;
  return (
    <div className={"flex items-center gap-1 " + (nowrap ? "flex-nowrap" : "flex-wrap")}>
      {items.map((it, idx) => (
        <Img
          key={it.key + idx}
          src={itemIcon(it.key)}
          alt={it.name}
          className="h-6 w-8 max-w-none shrink-0 rounded border border-line/70 object-cover"
        />
      ))}
      {shard && (
        <span title="Aghanim's Shard" className="rounded bg-accent-soft px-1.5 py-0.5 text-[10px] font-bold text-accent">
          Shard
        </span>
      )}
      {scepter && (
        <span title="Aghanim's Scepter" className="rounded bg-accent-soft px-1.5 py-0.5 text-[10px] font-bold text-accent">
          Aghs
        </span>
      )}
    </div>
  );
}

export default function Players({ k, D, open, review }: Props) {
  const [details, setDetails] = useState<MatchDetails | null>(null);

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

  // Group who killed the player most often.
  const killers = useMemo(() => {
    const map = new Map<string, number[]>();
    for (const [t, killer] of me.dead) {
      const list = map.get(killer) ?? [];
      list.push(t);
      map.set(killer, list);
    }
    return [...map.entries()]
      .map(([hero, times]) => ({
        hero,
        times,
        unit: D.players.find((p) => p.hero === hero)?.unit,
      }))
      .sort((a, b) => b.times.length - a.times.length);
  }, [me.dead, D.players]);

  const share = (p: Player) =>
    Math.round(((p.kills + p.assists) * 100) / Math.max(1, D.score[p.ally ? 0 : 1]));

  const duelSummary = useMemo(() => {
    const wins: string[] = [];
    const losses: string[] = [];
    if (me.net_worth > opp.net_worth + 1000) wins.push("нетворсу");
    else if (opp.net_worth > me.net_worth + 1000) losses.push("нетворсу");
    if (me.hero_damage > opp.hero_damage * 1.15) wins.push("урону по героям");
    else if (opp.hero_damage > me.hero_damage * 1.15) losses.push("урону по героям");
    if (me.tower_damage > opp.tower_damage * 1.25) wins.push("пушу");
    else if (opp.tower_damage > me.tower_damage * 1.25) losses.push("пушу");

    if (wins.length && !losses.length) return `Ты обошёл ${opp.hero} по ${wins.join(" и ")}.`;
    if (losses.length && !wins.length) return `${opp.hero} переиграл тебя по ${losses.join(" и ")}. Посмотри его сборку ниже.`;
    if (wins.length && losses.length) return `Ты сильнее по ${wins.join(", ")}, но уступил ${opp.hero} по ${losses.join(", ")}.`;
    return `По цифрам вы с ${opp.hero} сыграли почти на равных.`;
  }, [me, opp]);

  const groups: { title: string; score: number; players: { p: Player; slot: number }[]; ally: boolean }[] = [
    {
      title: "Твоя команда",
      score: D.score[0],
      players: D.players.map((p, slot) => ({ p, slot })).filter((x) => x.p.ally),
      ally: true,
    },
    {
      title: "Враги",
      score: D.score[1],
      players: D.players.map((p, slot) => ({ p, slot })).filter((x) => !x.p.ally),
      ally: false,
    },
  ];

  return (
    <motion.div variants={stagger} initial="hidden" animate="shown" className="grid grid-cols-[minmax(0,1fr)] gap-4">
      {/* Section 1: Direct Head-to-Head Matchup (YOU vs your direct opponent) */}
      <motion.section variants={item} className="card p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">Твоя дуэль: ты против прямого оппонента</h2>
            <p className="text-[13px] text-dim">{duelSummary}</p>
          </div>
          <button
            className="btn min-h-[34px] px-3 py-1 text-[13px]"
            title="Открыть этот же матч глазами вражеского оппонента, чтобы посмотреть его позиционку и тайминги"
            onClick={() => review(opp.hero)}
          >
            Глазами {opp.hero}
          </button>
        </div>

        <div className="mb-4 grid grid-cols-2 items-center gap-4 border-b border-line pb-4">
          <div className="flex items-center gap-3">
            <Img src={portrait(me.unit)} className="h-11 w-20 shrink-0 rounded-xl max-[519px]:hidden object-cover ring-2 ring-good" />
            <div className="min-w-0">
              <div className="font-bold text-good">{me.hero} (ты)</div>
              <div className="text-[13px] text-dim">
                {me.kills} / {me.deaths} / {me.assists} · участие {share(me)}%
              </div>
            </div>
          </div>

          <div className="flex items-center justify-end gap-3 text-right">
            <div className="min-w-0">
              <div className="font-bold text-bad">{opp.hero}</div>
              <div className="text-[13px] text-dim">
                {opp.kills} / {opp.deaths} / {opp.assists} · участие {share(opp)}%
              </div>
            </div>
            <Img src={portrait(opp.unit)} className="h-11 w-20 shrink-0 rounded-xl max-[519px]:hidden object-cover ring-2 ring-bad" />
          </div>
        </div>

        <div className="grid gap-2.5">
          <CompareBar label="Нетворс" left={me.net_worth} right={opp.net_worth} />
          <CompareBar label="GPM" left={me.gold_per_min} right={opp.gold_per_min} />
          <CompareBar label="Крипы" left={me.last_hits} right={opp.last_hits} />
          <CompareBar label="Урон" left={me.hero_damage} right={opp.hero_damage} />
          <CompareBar label="Здания" left={me.tower_damage} right={opp.tower_damage} />
          <CompareBar label="Смерти" left={me.deaths} right={opp.deaths} lowerIsBetter />
        </div>

        {(myDetail?.items.length || oppDetail?.items.length) && (
          <div className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-2">
            <div>
              <div className="mb-1.5 text-[12px] font-semibold text-dim">Твоя сборка</div>
              <ItemStrip items={myDetail?.items} shard={myDetail?.shard} scepter={myDetail?.scepter} />
            </div>
            <div>
              <div className="mb-1.5 text-[12px] font-semibold text-dim">Сборка {opp.hero}</div>
              <ItemStrip items={oppDetail?.items} shard={oppDetail?.shard} scepter={oppDetail?.scepter} />
            </div>
          </div>
        )}
      </motion.section>

      {/* Section 2: Who killed you (actionable links to deaths) */}
      {killers.length > 0 && (
        <motion.section variants={item} className="card p-4">
          <div className="mb-2 text-[13px] font-semibold">Кто тебя убивал в этой катке</div>
          <div className="flex flex-wrap gap-2">
            {killers.map((kObj) => (
              <div key={kObj.hero} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-raised/60 px-3 py-1.5 text-[13px]">
                {kObj.unit && <Img src={portrait(kObj.unit)} className="h-6 w-10 rounded object-cover" />}
                <b className="text-bad">{kObj.hero}</b>
                <span className="text-dim">×{kObj.times.length}</span>
                <span className="flex flex-wrap gap-1.5">
                  {kObj.times.map((t) => (
                    <TimeButton key={t} t={Math.max(0, t - 5)} open={open}>
                      {tm(t)}
                    </TimeButton>
                  ))}
                </span>
              </div>
            ))}
          </div>
        </motion.section>
      )}

      {/* Section 3: Full teams scoreboard with items + explained "Глазами героя" action */}
      <motion.section variants={item} className="card overflow-x-auto p-5">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-semibold">Составы и сборки</h2>
          <p className="text-[12px] text-dim">
            «Глазами героя» открывает этот матч от лица другого игрока, чтобы подсмотреть его фарм и позиционку.
          </p>
        </div>

        <div className="grid gap-5">
          {groups.map((group) => (
            <div key={group.title}>
              <div className="mb-1.5 flex items-center gap-2 text-[13px] font-bold">
                <span className={group.ally ? "text-good" : "text-bad"}>{group.title}</span>
                <span className="font-mono text-dim">· {group.score} киллов</span>
              </div>
              <table className="w-full min-w-[740px] text-[13px] whitespace-nowrap">
                <thead className="text-dim">
                  <tr className="[&>th]:px-2 [&>th]:py-1.5 [&>th]:text-right [&>th]:font-medium [&>th:first-child]:text-left [&>th:nth-child(2)]:text-left">
                    <th>Герой</th>
                    <th>Сборка</th>
                    <th>У / С / П</th>
                    <th>Участие</th>
                    <th>Нетворс</th>
                    <th>Урон</th>
                    <th>Здания</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {group.players.map(({ p, slot }) => {
                    const pd = details?.available ? details.players?.[slot] : undefined;
                    return (
                      <tr
                        key={p.hero}
                        className={
                          "border-t border-line transition-colors hover:bg-raised [&>td]:px-2 [&>td]:py-2 [&>td]:text-right [&>td:first-child]:text-left [&>td:nth-child(2)]:text-left " +
                          (p.me ? "bg-accent-soft" : "")
                        }
                      >
                        <td>
                          <span className="flex items-center gap-2">
                            <Img src={portrait(p.unit)} className="h-6 w-11 max-w-none shrink-0 rounded object-cover" />
                            <span>
                              <b className={p.ally ? "text-good" : "text-bad"}>{p.hero}</b>
                              {p.me && <span className="ml-1.5 rounded bg-accent/20 px-1 py-0.5 text-[10px] font-bold text-accent">ТЫ</span>}
                              <span className="block text-[11px] text-dim">{roleLabel(D, slot)} · {p.gold_per_min} GPM</span>
                            </span>
                          </span>
                        </td>
                        <td>
                          <ItemStrip items={pd?.items} shard={pd?.shard} scepter={pd?.scepter} nowrap />
                        </td>
                        <td className="font-mono">{[p.kills, p.deaths, p.assists].join(" / ")}</td>
                        <td>{share(p)}%</td>
                        <td className="font-semibold">{fmt(p.net_worth)}</td>
                        <td>{fmt(p.hero_damage)}</td>
                        <td>{fmt(p.tower_damage)}</td>
                        <td>
                          {!p.me && (
                            <button
                              className="time text-[12px]"
                              title={`Импортировать матч глазами ${p.hero}`}
                              onClick={() => review(p.hero)}
                            >
                              Глазами героя
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </motion.section>
    </motion.div>
  );
}
