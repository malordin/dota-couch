export type Player = {
  hero: string;
  unit: string;
  kills: number;
  deaths: number;
  assists: number;
  hero_damage: number;
  tower_damage: number;
  net_worth: number;
  gold_per_min: number;
  last_hits: number;
  ally: boolean;
  me: boolean;
  dead: [number, string][];
  buybacks: number[];
  quick: [number, number][];
  losses: [number, string][];
  /** Present once OpenDota has parsed the match. */
  obs_placed?: number | null;
  sen_placed?: number | null;
  observer_kills?: number | null;
  sentry_kills?: number | null;
  camps_stacked?: number | null;
  stuns?: number | null;
  hero_healing?: number | null;
  damage_taken?: number;
  /** Totals over the teamfights only. */
  fight_damage?: number;
  fight_healing?: number;
  fight_casts?: number;
  fight_kills?: number;
  fights_in?: number;
  /** [name, gold, why] of items that make no sense on this hero in this match. */
  odd_items?: [string, number, string?][];
};

export type Report = {
  id: number;
  start: number;
  duration: number;
  player: number;
  team: number;
  won: boolean;
  score: [number, number];
  lead: number[];
  swings: {
    minute: number;
    lost: number;
    buildings: string[];
    deaths: [number, string, string][];
  }[];
  players: Player[];
  parsed: boolean;
  fights: [number, number][];
};

export type PlayerDetail = {
  networth_t: number[];
  lane_role: number;
  dead_s: number;
  gold_reasons: {
    creeps: number;
    neutrals: number;
    heroes: number;
    buildings: number;
    death_loss: number;
  };
  items: { key: string; name: string }[];
  shard: boolean;
  scepter: boolean;
  timings: { key: string; name: string; cost: number; time: number }[];
};

export type MatchDetails = {
  available: boolean;
  players?: PlayerDetail[];
};

export type Game = {
  key: string;
  unit: string;
  reviewed: boolean;
  id: number;
  start: number;
  hero: string;
  won: boolean;
  ready: boolean;
  /** Somebody else's hero, added by hand. */
  other: boolean;
  kills?: number;
  deaths?: number;
  assists?: number;
};

/** [name, x, y, side, seenByRadiant, seenByDire, lifeState] */
export type Unit = [string, number, number, number, number, number, number];

export type Frame = {
  t: number;
  hp: number;
  mana: number;
  flags: string[];
  buttons: Record<string, [string, number, number]>;
  units: Unit[];
  seen_by_enemy: number;
};

/** [t, kind, actor, target, inflictor, value] */
export type LogEvent = [number, string, string, string, string, number];
/** [t, orderType, ability, ...] */
export type Order = [number, string, string, ...unknown[]];

/** [t, caster slot, ability or item key, target slot or -1, aimed point] */
export type Cast = [number, number, string, number, [number, number] | null];
/** [t, slot, control flags, hp, max hp] */
export type HeroState = [number, number, string[], number, number];

export type Window = {
  /** Absent for matches whose raw replay was deleted before these were collected. */
  casts?: Cast[];
  states?: HeroState[];
  /** [t, attacker, hero hit, damage]. Absent when the replay was deleted before these were collected. */
  hits?: [number, string, string, number][];
  frames: Frame[];
  events: LogEvent[];
  orders: Order[];
  start: number;
  end: number;
};

export type Status = {
  /** When Steam's list of matches was last read, in seconds since 1970. */
  checked: number;
  profile: number | null;
  account: number;
  /** From the Steam profile, once OpenDota has answered. */
  name: string | null;
  avatar: string | null;
  private: boolean | null;
  importing: string | null;
  problem: string;
  verified: boolean;
  auto_count: number;
  device: { state: "idle" | "starting" | "code" | "ready" | "error"; code?: string };
  /** stale: the review was written before the detailed match data arrived. */
  ai?: {
    state: "none" | "queued" | "running" | "ready" | "error";
    text?: string;
    stale?: boolean;
    /** A repeated review didn't work out: this is the earlier one. */
    failed?: boolean;
  };
};

export type ChatMessage = {
  role: "user" | "coach";
  text: string;
  images?: number;
  auto?: boolean;
  clock?: number | null;
  at?: number;
  seen?: string;
};

export type LiveHistoryItem = {
  match: string;
  date: number;
  hero: string | null;
  unit: string | null;
  won: boolean | null;
  exchanges: number;
  key: string | null;
};

/** What Dota itself reports about the player's own hero during a match. */
export type LiveGame = {
  clock: number;
  score: [number, number];
  hero: string;
  level: number;
  alive: boolean;
  respawn: number;
  kills: number;
  deaths: number;
  assists: number;
  last_hits: number;
  gold: number;
  gpm: number;
  xpm: number;
  buyback_cost: number;
  buyback_cooldown: number;
  items: string[];
  stash: string[];
  neutral: string[];
};

export type LiveState = {
  ready: boolean;
  busy: boolean;
  messages: ChatMessage[];
  game: LiveGame | null;
  /** Seconds since the game last reported. */
  age: number | null;
  /** Said unasked, right after a death with the ultimate unused. */
  alert: { id: string; text: string } | null;
  /** What the coach is thinking about unprompted (a hotkey screenshot, a death), and why that last failed. */
  asking: string;
  problem: string;
  /** The stored match the game last talked about. */
  report: string | null;
  /** What keeps going wrong, counted from the replays. */
  habits: { id: string; title: string; stat: string; remind: string }[];
};

/** Posts a question and feeds the answer to `update` as it is written. */
export async function ask(path: string, body: unknown, update: (text: string, lookingUp: boolean) => void) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "X-Coach": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok || !response.body) {
    const x = await response.json().catch(() => ({}));
    throw new Error(x.error || "Сервер недоступен. Код " + response.status);
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let answer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop()!;
    for (const line of lines) {
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.error) throw new Error(event.error);
      if (event.delta) answer += event.delta;
      if (event.text !== undefined) answer = event.text;
      update(answer, Boolean(event.tool));
    }
  }
}

export async function request<T>(path: string, post = false, body?: unknown): Promise<T> {
  const response = await fetch(
    path,
    post
      ? {
          method: "POST",
          headers: { "X-Coach": "1", "Content-Type": "application/json" },
          body: body ? JSON.stringify(body) : undefined,
        }
      : {},
  );
  if (!response.ok) {
    const x = await response.json().catch(() => ({}));
    throw new Error(x.error || "Сервер недоступен. Код " + response.status);
  }
  return response.json();
}
