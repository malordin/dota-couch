"use client";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import type { Game } from "@/lib/api";
import { dateOf, portrait } from "@/lib/format";
import { Icon, Img } from "./ui";

export const Logo = () => (
  <a href="/" className="flex items-center gap-2.5 text-[19px] font-extrabold tracking-tight">
    <svg viewBox="0 0 32 32" width="28" height="28" aria-hidden="true" className="fill-brand">
      <path d="M1 4h13l5 5H7v12l-6-5zM31 28H18l-5-5h12V11l6 5zM12 11l9 5-9 5z" />
    </svg>
    Dota Coach
  </a>
);

export function ThemeToggle() {
  const [theme, setTheme] = useState("dark");
  useEffect(() => setTheme(document.documentElement.dataset.theme || "dark"), []);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      id="theme"
      className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-line transition hover:bg-raised active:scale-90"
      aria-label={next === "light" ? "Светлая тема" : "Тёмная тема"}
      title={next === "light" ? "Светлая тема" : "Тёмная тема"}
      onClick={() => {
        document.documentElement.dataset.theme = next;
        localStorage.theme = next;
        setTheme(next);
      }}
    >
      <motion.span key={theme} initial={{ rotate: -90, scale: 0.4, opacity: 0 }} animate={{ rotate: 0, scale: 1, opacity: 1 }}>
        <Icon name={theme === "dark" ? "sun" : "moon"} />
      </motion.span>
    </button>
  );
}

type Props = {
  /** Name and picture of the Steam profile, once the server has read them. */
  name?: string | null;
  avatar?: string | null;
  games: Game[] | null;
  current: string;
  importing: string | null;
  pick: (key: string) => void;
  add: () => void;
  profile: () => void;
  live: boolean;
  goLive: () => void;
  refresh: () => void;
  refreshing: boolean;
};

export default function Sidebar({ name, avatar, games, current, importing, pick, add, profile, live, goLive, refresh, refreshing }: Props) {
  const days = new Map<string, Game[]>();
  for (const g of games ?? []) {
    const day = dateOf(g.start, false);
    days.set(day, [...(days.get(day) ?? []), g]);
  }
  return (
    <div className="flex h-full flex-col">
      <div className="px-4 pt-5 pb-3">
        <Logo />
      </div>
      <div className="grid gap-2 px-3 pb-2">
        <button
          id="golive"
          className={"btn w-full " + (live ? "btn-primary" : "")}
          aria-current={live || undefined}
          onClick={goLive}
        >
          <Icon name="play" size={15} fill /> Помощь в игре
        </button>
        <div className="grid grid-cols-2 gap-2">
          <button id="new" className="btn px-2" onClick={add} title="Добавить матч по номеру">
            <Icon name="plus" /> Добавить
          </button>
          <button id="refresh" className="btn px-2" onClick={refresh} disabled={refreshing} title="Обновить список матчей">
            <span className={refreshing ? "animate-spin" : ""}>
              <Icon name="refresh" size={16} />
            </span>
            Обновить
          </button>
        </div>
      </div>
      {importing && (
        <p className="flex items-center gap-2 px-4 py-1 text-[13px] text-dim">
          <span className="spinner" /> Загружаю {importing}
        </p>
      )}
      <nav id="library" aria-label="Мои матчи" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {!games &&
          Array.from({ length: 7 }, (_, i) => <div key={i} className="skeleton mx-2 my-2 h-11" />)}
        {games && !games.length && <p className="px-2 py-4 text-dim">Пока нет сохранённых матчей.</p>}
        {[...days].map(([day, list]) => (
          <section key={day}>
            <h3 className="px-2 pt-3 pb-1 text-[12px] text-dim">{day}</h3>
            {list.map((g) => (
              <button
                key={g.key}
                data-game={g.key}
                aria-current={(!live && g.key === current) || undefined}
                onClick={() => pick(g.key)}
                className="group relative flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left"
              >
                {!live && g.key === current ? (
                  <motion.i
                    layoutId="match"
                    transition={{ type: "spring", stiffness: 420, damping: 36 }}
                    className="absolute inset-0 rounded-xl bg-raised"
                  />
                ) : (
                  <i className="absolute inset-0 rounded-xl bg-raised opacity-0 transition-opacity group-hover:opacity-50" />
                )}
                <span className={"absolute top-3 bottom-3 left-0 w-[3px] rounded-full " + (g.won ? "bg-good" : "bg-bad")} />
                <Img src={portrait(g.unit)} className="relative h-8 w-14 shrink-0 rounded-md object-cover" />
                <span className="relative min-w-0 flex-1">
                  <span className="flex items-center gap-1.5 text-[14px] font-semibold">
                    <span className="truncate">{g.hero}</span>
                    {g.reviewed && (
                      <span className="shrink-0 rounded bg-accent-soft px-1 text-[10px] font-semibold text-accent">разбор</span>
                    )}
                  </span>
                  <span className="block truncate text-[12px] text-dim">
                    {g.won ? "Победа" : "Поражение"}
                    {g.ready ? "" : " · без повтора"}
                    {g.other && <b className="text-accent"> · чужой герой</b>}
                  </span>
                </span>
                {g.kills !== undefined && (
                  <span className={"relative text-[13px] font-semibold " + (g.won ? "text-good" : "text-bad")}>
                    {g.kills}/{g.deaths}/{g.assists}
                  </span>
                )}
              </button>
            ))}
          </section>
        ))}
      </nav>
      <div className="flex items-center gap-2 border-t border-line p-3">
        <button
          id="account"
          onClick={profile}
          className="flex min-w-0 flex-1 items-center gap-3 rounded-xl p-1.5 text-left transition-colors hover:bg-raised"
          aria-label="Профиль и настройки"
        >
          {avatar ? (
            <img alt="" className="h-9 w-9 rounded-full object-cover" src={avatar} />
          ) : (
            <span className="h-9 w-9 shrink-0 rounded-full bg-raised" />
          )}
          <span className="min-w-0">
            <span className="block truncate text-[14px] font-semibold">{name ?? "Мой аккаунт"}</span>
            <span className="block text-[12px] text-dim">Профиль и настройки</span>
          </span>
        </button>
        <ThemeToggle />
      </div>
    </div>
  );
}
