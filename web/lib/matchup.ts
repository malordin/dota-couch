import type { MatchDetails, Player, Report } from "./api";
import { fmt } from "./format";

export const itemIcon = (key: string) =>
  `https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/items/${key}.png`;

export function fmtK(v: number): string {
  const abs = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (abs >= 1000) return `${sign}${(abs / 1000).toFixed(1)}к`;
  return `${sign}${fmt(abs)}`;
}

export function fmtSignedK(v: number): string {
  const abs = Math.abs(v);
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  if (abs >= 1000) return `${sign}${(abs / 1000).toFixed(1)}к`;
  return `${sign}${fmt(abs)}`;
}

/** Rank 0..4 by net worth inside one's own team. */
function teamRank(players: Player[], slot: number): number {
  const ally = players[slot].ally;
  const sorted = players
    .map((p, i) => ({ i, nw: p.net_worth, ally: p.ally }))
    .filter((x) => x.ally === ally)
    .sort((a, b) => b.nw - a.nw);
  return sorted.findIndex((x) => x.i === slot);
}

/** Finds the enemy player closest in role/networth tier to the user (e.g. carry vs carry). */
export function findOpponent(D: Report, details: MatchDetails | null): number {
  const meSlot = D.player;
  const myRank = teamRank(D.players, meSlot);
  const enemies = D.players
    .map((p, slot) => ({ p, slot, rank: teamRank(D.players, slot) }))
    .filter((e) => !e.p.ally);

  if (details?.available && details.players?.[meSlot]) {
    const myRole = details.players[meSlot].lane_role;
    // Prefer enemy with same lane_role and closest networth rank (e.g. carry vs carry, mid vs mid).
    const sameRole = enemies.filter((e) => details.players?.[e.slot]?.lane_role === myRole && myRole > 0);
    if (sameRole.length) {
      sameRole.sort((a, b) => Math.abs(a.rank - myRank) - Math.abs(b.rank - myRank));
      return sameRole[0].slot;
    }
  }

  enemies.sort((a, b) => Math.abs(a.rank - myRank) - Math.abs(b.rank - myRank));
  return enemies[0]?.slot ?? (D.player < 5 ? 5 : 0);
}

export function roleLabel(D: Report, slot: number): string {
  const rank = teamRank(D.players, slot);
  if (rank <= 2) return "кор";
  return "саппорт";
}
