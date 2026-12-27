/** Turns a raw replay window into the guided steps, the full log and the control bands. */
import { request, type Frame, type LogEvent, type Report, type Window } from "./api";
import { plural, tm } from "./format";

export type Step = {
  t: number;
  what: string;
  note?: string;
  important?: boolean;
  actor?: string;
  id?: string;
  state?: string;
  last?: number;
  count?: number;
};
export type Band = { from: number; to: number; name: string; color: string };

export const STATES: Record<string, string> = {
  silence: "Сайленс",
  taunt: "Таунт",
  stun: "Стан",
  mute: "Мьют",
  root: "Рут",
  disarm: "Дизарм",
  dead: "Мёртв",
  hex: "Хекс",
  nightmare: "Сон",
  command_restricted: "Без управления",
  blocked: "Контроль",
  mana: "Нет маны",
  possible: "Можно было",
  cd: "КД",
};

/** The same states as a sentence about the player. */
const ON_YOU: Record<string, string> = {
  dead: "Ты мёртв",
  stun: "Ты в стане",
  hex: "Ты в хексе",
  nightmare: "Тебя усыпили",
  taunt: "Ты под таунтом",
  command_restricted: "Ты не управляешь героем",
};

const NAMES: Record<string, string> = {
  shredder_return_chakram: "Возврат чакрама",
  MagicWand: "Magic Wand",
  item_shivas_guard: "Шива",
  item_tpscroll: "Телепорт",
  TeleportScroll: "Телепорт",
  item_blink: "Блинк",
  Shivas_Guard: "Шива",
  BlinkDagger: "Блинк",
  PowerTreads: "ПТ",
  Lotus_Orb: "Лотус",
  Shredder_WhirlingDeath: "Whirling Death",
  Shredder_TimberChain: "Timber Chain",
  Shredder_Chakram: "Chakram",
  Shredder_ReturnChakram: "Возврат чакрама",
  enigma_black_hole_pull: "Black Hole",
  enigma_black_hole_pull_scepter: "Притяжение Black Hole",
  skywrath_mage_ancient_seal: "Ancient Seal",
  axe_berserkers_call: "Berserker’s Call",
  drowranger_wave_of_silence: "Gust",
  drowranger_wave_of_silence_knockback: "Отталкивание Gust",
  axe_culling_blade: "Culling Blade",
  stunned: "Оглушение",
  dota_unknown: "Атака",
  item_lotus_orb: "Лотус",
  MOVE_TO_POSITION: "Движение",
  ATTACK_TARGET: "Атака цели",
};

const HARD = ["dead", "stun", "taunt", "hex", "nightmare", "command_restricted"];
export const hard = (flags: string[]) => flags.find((x) => HARD.includes(x));

const objectName = (skill: string) => (skill === "Шива" ? "Шиву" : "«" + skill + "»");

const ITEM_FALLBACK: Record<string, string> = {
  invis_sword: "Shadow Blade",
  silver_edge: "Silver Edge",
  sheepstick: "Scythe of Vyse",
  cyclone: "Eul's Scepter of Divinity",
  wind_waker: "Wind Waker",
  sphere: "Linken's Sphere",
  bfury: "Battle Fury",
  lesser_crit: "Crystalys",
  greater_crit: "Daedalus",
  assault: "Assault Cuirass",
  pipe: "Pipe of Insight",
  vladmir: "Vladmir's Offering",
  manta: "Manta Style",
  orchid: "Orchid Malevolence",
  bloodthorn: "Bloodthorn",
  skadi: "Eye of Skadi",
  heart: "Heart of Tarrasque",
  ultimate_scepter: "Aghanim's Scepter",
  aghanims_shard: "Aghanim's Shard",
  black_king_bar: "Black King Bar",
  blade_mail: "Blade Mail",
  force_staff: "Force Staff",
  hurricane_pike: "Hurricane Pike",
  glimmer_cape: "Glimmer Cape",
  aeon_disk: "Aeon Disk",
  refresher: "Refresher Orb",
  diffusal_blade: "Diffusal Blade",
  disperser: "Disperser",
  nullifier: "Nullifier",
  abyssal_blade: "Abyssal Blade",
  ethereal_blade: "Ethereal Blade",
  crimson_guard: "Crimson Guard",
  guardian_greaves: "Guardian Greaves",
  mekansm: "Mekansm",
  satanic: "Satanic",
  armlet: "Armlet of Mordiggian",
  hand_of_midas: "Hand of Midas",
  heavens_halberd: "Heaven's Halberd",
  rod_of_atos: "Rod of Atos",
  gungir: "Gleipnir",
  spirit_vessel: "Spirit Vessel",
  urn_of_shadows: "Urn of Shadows",
  solar_crest: "Solar Crest",
  ghost: "Ghost Scepter",
  sange_and_yasha: "Sange and Yasha",
  kaya_and_sange: "Kaya and Sange",
  yasha_and_kaya: "Yasha and Kaya",
  devastator: "Parasma",
  angels_demise: "Khanda",
  travel_boots: "Boots of Travel",
  travel_boots_2: "Boots of Travel 2",
  overwhelming_blink: "Overwhelming Blink",
  swift_blink: "Swift Blink",
  arcane_blink: "Arcane Blink",
  dust: "Dust of Appearance",
  smoke_of_deceit: "Smoke of Deceit",
};

const loadedNames: Record<string, string> = {};
let namesLoading: Promise<void> | undefined;

/** Loads official item and ability display names from /live/names once per page. */
export function loadItemNames(): Promise<void> {
  return (namesLoading ??= request<Record<string, string>>("/live/names")
    .then((dict) => {
      for (const [dname, url] of Object.entries(dict)) {
        const m = url.match(/\/(items|abilities)\/([^/?#]+)\.png/i);
        if (!m) continue;
        const kind = m[1].toLowerCase();
        const key = m[2].toLowerCase();
        if (kind === "items") {
          loadedNames["item_" + key] = dname;
          if (!loadedNames[key]) loadedNames[key] = dname;
        } else if (!loadedNames[key]) {
          loadedNames[key] = dname;
        }
      }
    })
    .catch(() => {
      namesLoading = undefined;
    }));
}

export function label(D: Report, value: string): string {
  let s = String(value || "").replace(/^(Ability_|Item_|modifier_)/, "");
  if (NAMES[s]) return NAMES[s];
  const snake = s.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
  const bare = snake.replace(/^item_/, "");
  if (loadedNames[snake]) return loadedNames[snake];
  if (loadedNames["item_" + bare]) return loadedNames["item_" + bare];
  if (ITEM_FALLBACK[bare]) return ITEM_FALLBACK[bare];
  if (loadedNames[bare]) return loadedNames[bare];
  const unit = D.players.map((p) => p.unit.slice(14)).find((x) => s.toLowerCase().startsWith(x + "_"));
  if (unit) s = s.slice(unit.length + 1);
  return s
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/^item_/, "")
    .replaceAll("_", " ")
    .replace(/(?:^| )[a-z]/g, (m) => m.toUpperCase());
}

const heroName = (D: Report, id: string) =>
  D.players.find((p) => p.unit === "npc_dota_hero_" + id)?.hero ||
  (/tower/.test(id)
    ? "Башня"
    : /creep/.test(id)
      ? "Крип"
      : id === "dota_unknown"
        ? "Источник неизвестен"
        : label(D, id));

const SOFT = ["silence", "mute", "root", "disarm"];

/** What is on the hero right now: a short name and, where it isn't obvious, what it takes away. */
export function control(flags: string[]) {
  const h = hard(flags);
  if (h) return { name: STATES[h], color: h === "dead" ? "#9d96b8" : "#ff8a72", note: "" };
  const soft = SOFT.filter((x) => flags.includes(x));
  if (!soft.length) return null;
  const silence = soft.includes("silence");
  const mute = soft.includes("mute");
  const note =
    silence && mute
      ? "ни скиллы, ни предметы"
      : silence
        ? "скиллы нельзя, предметы можно"
        : mute
          ? "предметы нельзя"
          : soft.includes("root")
            ? "блинк и рывки не работают"
            : "бить нельзя";
  return { name: soft.map((x) => STATES[x]).join(" + "), color: silence ? "#c58bff" : "#f5cf63", note };
}

export function reason(r: Frame): string {
  const h = hard(r.flags);
  if (h) return ON_YOU[h];
  const c = control(r.flags);
  return c ? "На тебе " + c.name.toLowerCase() + ": " + c.note : "На тебе нет контроля";
}

export function sample(frames: Frame[], t: number): number {
  let lo = 0;
  let hi = frames.length;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t <= t + 0.0001) lo = mid;
    else hi = mid;
  }
  return lo;
}

function describe(D: Report, [t, k, a, b, n, v]: LogEvent): Step {
  const me = D.players[D.player].unit.slice(14);
  const self = a === me;
  const target = b === me;
  const who = self ? "Ты" : heroName(D, a);
  const to = target ? "тебя" : heroName(D, b);
  const skill = label(D, n);
  let what = "";
  let note = "";
  let important = false;
  if (k === "DEATH") {
    what = target ? "Ты погиб · " + who : who + " убил " + to;
    note = n === "dota_unknown" ? "Герой погиб." : "Последний удар: " + skill + ".";
    important = target || D.players.some((p) => p.unit === "npc_dota_hero_" + b);
  } else if (k === "DAMAGE") {
    what = who + " → " + (target ? "ты" : to) + " · " + v + " урона (" + skill + ")";
  } else if (k === "ABILITY" || k === "ITEM") {
    what =
      who +
      " применил " +
      objectName(skill) +
      (b !== "dota_unknown" && a !== b ? " на " + to : a === b ? " на себя" : "");
    note = "Игра зарегистрировала применение " + (k === "ITEM" ? "предмета." : "способности.");
    important = self;
  } else if (k === "MODIFIER_ADD" || k === "MODIFIER_REMOVE") {
    const done = k === "MODIFIER_REMOVE";
    what =
      (done ? "Закончился эффект " : "Начал действовать эффект ") +
      skill +
      (target ? " на тебе" : " на герое " + to) +
      " · источник: " +
      who;
    if (!done && target && !self) {
      const rules: [RegExp, string, string][] = [
        [
          /black_hole_pull$/,
          "затянула тебя в Black Hole",
          "Это стан: ни скиллы, ни предметы не нажать.",
        ],
        [/berserkers_call$/, "заставил тебя атаковать его", "Это таунт: ты не управляешь героем."],
        [/ancient_seal$|wave_of_silence$/, "дал тебе сайленс", skill + ": скиллы нельзя, предметы можно."],
        [/stunned$/, "дал тебе стан", "Ни скиллы, ни предметы не нажать."],
        [/hex$/, "дал тебе хекс", "Ни скиллы, ни предметы не нажать."],
      ];
      const rule = rules.find((x) => x[0].test(n));
      if (rule) {
        const female =
          (who === "Drow Ranger" && rule[1].endsWith("сайленс")) || (who === "Enigma" && rule[1].endsWith("стан"));
        what = who + " " + (female ? rule[1].replace(/^дал /, "дала ") : rule[1]);
        note = rule[2];
        important = true;
      }
    }
  } else what = who + " → " + to + " · " + skill + " " + (v || "");
  return { t, what, note, important, actor: a };
}

export function buildEpisode(D: Report, W: Window, startAt: number, endAt: number) {
  const inside = (t: number) => t >= startAt && t <= endAt;
  const all: Step[] = W.events.filter((e) => inside(e[0])).map((e) => describe(D, e));
  const main: Step[] = all.filter((e) => e.important);
  const groups = new Map<string, Step>();

  for (const [t, k, name] of W.orders) {
    if (!inside(t) || !k.startsWith("CAST")) continue;
    const id = name.replace(/^(Ability_|Item_)/, "");
    const r = W.frames[sample(W.frames, t)];
    let state = r.buttons[id]?.[0];
    const skill = label(D, id);
    if (state === "blocked") state = hard(r.flags) || state;
    const denied = Boolean(state && state !== "possible");
    all.push({
      t,
      what: "Ты попытался применить " + objectName(skill) + (denied ? " · " + STATES[state!].toLowerCase() : ""),
    });
    if (!denied || state === "dead") continue;
    const last = groups.get(id + state);
    if (
      last &&
      !W.frames.some((f) => f.t > last.last! && f.t < t && f.buttons[id]?.[0] !== r.buttons[id][0])
    ) {
      last.last = t;
      last.count!++;
      continue;
    }
    const group: Step = { id, t, last: t, count: 1, state, what: "Не удалось применить " + objectName(skill) };
    groups.set(id + state, group);
    main.push(group);
  }

  for (const e of main) {
    if (!e.count) continue;
    const source = main.findLast(
      (q) =>
        q.actor &&
        q.t <= e.t &&
        e.t - q.t < 5 &&
        !W.frames.some((r) => r.t > q.t + 0.13 && r.t < e.t && !r.flags.includes(e.state!)) &&
        ((e.state === "stun" && /Black Hole|тебе стан/.test(q.what)) ||
          (e.state === "taunt" && q.what.includes("атаковать его"))),
    );
    const cause = source?.what.includes("Black Hole")
      ? "Ты в Black Hole, это стан."
      : source
        ? source.what + "."
        : "Причина: " + STATES[e.state!].toLowerCase() + ".";
    e.note =
      cause +
      (e.count > 1
        ? " С " +
          tm(e.t, true) +
          " до " +
          tm(e.last!, true) +
          " в повторе записано " +
          e.count +
          " " +
          plural(e.count, "попытка", "попытки", "попыток") +
          "."
        : "");
    if (source) e.actor = source.actor;
  }

  const bands: Band[] = [];
  let band: Band | undefined;
  let prev: "hard" | "soft" | "dead" | "" = "";
  for (const f of W.frames) {
    if (!inside(f.t)) continue;
    const now = control(f.flags);
    if (now?.name !== band?.name) {
      if (band) band.to = f.t;
      band = now ? { from: f.t, to: endAt, name: now.name, color: now.color } : undefined;
      if (band) bands.push(band);
    }
    const h = hard(f.flags);
    const mode = h === "dead" ? "dead" : h ? "hard" : now ? "soft" : "";
    if (mode === prev) continue;
    if (mode && mode !== "dead" && !main.some((e) => Math.abs(e.t - f.t) < 0.18 && e.actor && e.important))
      main.push({ t: f.t, what: h ? ON_YOU[h] : "На тебе " + now!.name.toLowerCase(), note: now!.note });
    if (prev === "hard" && mode !== "dead")
      main.push({ t: f.t, what: "Ты снова управляешь героем", note: reason(f) });
    prev = mode;
  }

  // Effects land a tick or two after the cast: move the step to the frame where control is really lost.
  for (const e of main) {
    if (e.count || !e.actor || !/затянул|тебе стан|заставил|тебе сайленс/.test(e.what)) continue;
    const f = W.frames.find(
      (r) =>
        r.t >= e.t &&
        r.t <= Math.min(endAt, e.t + 0.13) &&
        (/сайленс/.test(e.what) ? r.flags.includes("silence") : hard(r.flags)),
    );
    if (f && f.t > e.t) e.t = f.t;
  }
  main.sort((a, b) => a.t - b.t);

  const unique = main.filter((e, i) => !main.slice(0, i).some((q) => e.what === q.what && e.t - q.t < 0.15));
  const steps: Step[] = [];
  for (const e of unique) {
    const last = steps.at(-1);
    if (last && last.t === e.t) {
      const silenced = /дала? тебе сайленс/;
      if (silenced.test(last.what) && silenced.test(e.what)) {
        last.what = heroName(D, last.actor!) + " и " + heroName(D, e.actor!) + " дали тебе сайленс";
        last.note = "Два сайленса сразу: скиллы нельзя, готовые предметы можно.";
      } else last.note = e.what + ". " + (e.note || last.note);
    } else steps.push(e);
  }

  /** A first event right at the start: open on it instead of an empty "start" step. */
  const snap = steps.length && steps[0].t > startAt && steps[0].t - startAt < 0.25 ? steps[0].t : startAt;
  if (!steps.length || steps[0].t > startAt + 0.01)
    steps.unshift({
      t: startAt,
      what: "Начало эпизода",
      note: "Нажми «Далее», чтобы перейти к событию. «Смотреть» покажет, как герои двигались между событиями.",
    });
  if (endAt - steps.at(-1)!.t > 0.15)
    steps.push({ t: endAt, what: "Конец эпизода", note: "Можно вернуться к любому событию или выбрать другой фрагмент." });

  return { steps, events: all.sort((a, b) => a.t - b.t), bands, snap };
}

/** Effects that drag the hero somewhere: modifier, what happened to you, what did it. */
const CARRIED: [RegExp, string, string][] = [
  [/magnataur_skewer_impact$/, "увезли", "Skewer"],
  [/magnataur_horn_toss$/, "перекинули", "Horn Toss"],
  [/magnataur_shockwave_pull$/, "притянули", "Shockwave"],
  [/batrider_flaming_lasso$/, "увезли", "Flaming Lasso"],
  [/item_harpoon_pull$/, "притянули", "Harpoon"],
  [/item_forcestaff_active$/, "передвинули", "Force Staff"],
  [/item_hurricane_pike_active/, "отбросили", "Hurricane Pike"],
  [/pudge_meat_hook$/, "притянули", "Meat Hook"],
  [/dark_seer_vacuum$/, "стянули", "Vacuum"],
  [/enigma_black_hole_pull/, "затянули", "Black Hole"],
  [/mars_spear_impale$/, "увезли", "Spear"],
  [/earth_spirit_geomagnetic_grip$/, "притянули", "Geomagnetic Grip"],
  [/electric_vortex_pull$/, "притянули", "Electric Vortex"],
  [/invoker_deafening_blast_knockback$/, "отбросили", "Deafening Blast"],
  [/spiritbreaker_greater_bash_knockback$/, "отбросили", "Bash"],
  [/drowranger_wave_of_silence_knockback$/, "отбросили", "Gust"],
  [/tiny_toss$/, "швырнули", "Toss"],
  [/marci_grapple_victim_motion$/, "перебросили", "Dispose"],
  [/rubick_telekinesis$/, "перенесли", "Telekinesis"],
  [/knockback/, "отбросили", ""],
];

export type Move = {
  t: number;
  end: number;
  by: number;
  verb: string;
  skill: string;
  from: [number, number];
  dist: number;
};

/** When someone else moved the player: the game records it as an effect, the positions show how far. */
export function carries(D: Report, W: Window): Move[] {
  const me = D.players[D.player].unit.slice(14);
  const at = (t: number) => W.frames[sample(W.frames, t)].units[D.player];
  const moves: Move[] = [];
  for (const [t, kind, a, b, n] of W.events) {
    if (kind !== "MODIFIER_ADD" || b !== me || a === me) continue;
    const rule = CARRIED.find((x) => x[0].test(n));
    if (!rule) continue;
    const removed = W.events.find((e) => e[1] === "MODIFIER_REMOVE" && e[3] === me && e[4] === n && e[0] >= t);
    const end = Math.min(t + 3, removed ? removed[0] : t + 1);
    const from = at(t);
    const to = at(end + 0.1);
    const dist = Math.round(Math.hypot(to[1] - from[1], to[2] - from[2]) / 50) * 50;
    // Short nudges aren't news, and a jump across the map is a respawn or a teleport.
    if (dist < 200 || dist > 2500) continue;
    moves.push({
      t,
      end,
      by: D.players.findIndex((p) => p.unit === "npc_dota_hero_" + a),
      verb: rule[1],
      skill: rule[2],
      from: [from[1], from[2]],
      dist,
    });
  }
  return moves;
}

export const moveText = (m: Move) => `Тебя ${m.verb}${m.skill ? " " + m.skill : ""} на ${m.dist}`;

export function buttonIcon(D: Report, button: string): string[] {
  let a = button.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase();
  const unit = D.players[D.player].unit.slice(14);
  if (a === "blink_dagger") a = "blink";
  if (a === "teleport_scroll") a = "tpscroll";
  const base = "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/";
  if (a.startsWith(unit + "_")) return [base + "abilities/" + encodeURIComponent(a) + ".png"];
  // Replay class names don't always match item keys: PlateMail is "platemail" on the CDN.
  return [a, a.replaceAll("_", "")].map((x) => base + "items/" + encodeURIComponent(x) + ".png");
}
