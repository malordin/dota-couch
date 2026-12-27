"use client";
import { useReducedMotion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { request, type ChatMessage, type Report, type Window as ReplayWindow } from "@/lib/api";
import { isKeyCast, visibleCasts } from "@/lib/effects";
import { episodeAt, episodes, outcome, type Episode } from "@/lib/episodes";
import { deathsIn, dynamicView, framing, killText, moments, type CameraMode, type Moment } from "@/lib/fight";
import { plural, portrait, tm } from "@/lib/format";
import { MAP_IMAGE, between, drawMap } from "@/lib/map";
import { STATES, buildEpisode, buttonIcon, carries, control, hard, label, loadItemNames, sample } from "@/lib/replay";
import { AdviceNote } from "./Advice";
import Episodes from "./Episodes";
import FightReview from "./FightReview";
import ReviewNote, { hasReviewNote, hasReviewText } from "./ReviewNote";
import { Icon, Img } from "./ui";

export type Scene = { t: number; until?: number; n: number };
type Props = {
  k: string;
  D: Report;
  scene: Scene;
  open: (t: number, until?: number) => void;
  onTime: (t: number) => void;
  help: () => void;
  /** The stored review of the match, once there is one. */
  review?: string;
  /** In-game advice from this match, if any. */
  advice?: ChatMessage[];
};

/** How a death of the player went, counted on the server from the replay. */
type Death = { t: number; allies: number; enemies: number; has: string[]; ready: string[]; stunned: number };

function Face({ D, slot, size = "h-7 w-10" }: { D: Report; slot: number; size?: string }) {
  const p = D.players[slot];
  return (
    <Img
      src={portrait(p.unit)}
      alt={p.hero}
      className={size + " shrink-0 rounded-md object-cover ring-2 " + (p.ally ? "ring-good" : "ring-bad")}
    />
  );
}

/** The answer to "what was this and what did I do wrong", before any detail. */
function Summary({
  k,
  D,
  fight,
  deaths,
  hasNote,
  open,
}: {
  k: string;
  D: Report;
  fight?: Episode;
  deaths: Death[];
  hasNote: boolean;
  open: (t: number) => void;
}) {
  // The whole fight, not just the seconds on screen.
  const mine = fight?.died ? D.players[D.player].dead.find(([t]) => t >= fight.from - 1 && t <= fight.to + 1) : undefined;
  const facts = mine && deaths.find((d) => Math.abs(d.t - mine[0]) < 1);
  const result = fight ? outcome(fight) : undefined;
  const outnumbered = facts ? facts.enemies >= 2 && (facts.allies === 0 || facts.enemies - facts.allies >= 3) : false;
  const from = fight ? Math.floor(fight.from) : 0;
  return (
    <section id="summary" className="card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3
          className={
            "text-[20px] leading-tight font-extrabold " +
            (result?.tone === "good" ? "text-good" : result?.tone === "bad" ? "text-bad" : "")
          }
        >
          {result?.text ?? "Спокойный момент"}
        </h3>
        {fight && (
          <span className="rounded-md bg-raised px-2 py-0.5 font-mono text-[12px] text-dim">
            {tm(fight.from)}-{tm(fight.to)}
          </span>
        )}
      </div>
      {mine ? (
        <div className="mt-2.5 grid gap-2 text-[14px]">
          <p>
            <b className="text-bad">Ты умер в {tm(mine[0])}</b> (добил {mine[1]}).
          </p>
          {facts && (
            <>
              <div className="flex flex-wrap gap-2">
                <span className="rounded-lg bg-raised px-2.5 py-1 text-[13px]">
                  Рядом своих: <b className="text-good">{facts.allies}</b>, врагов: <b className="text-bad">{facts.enemies}</b>
                </span>
                {facts.stunned > 0 && (
                  <span className="rounded-lg bg-bad/15 px-2.5 py-1 text-[13px] text-bad">
                    В контроле <b>{facts.stunned} с</b> из 6
                  </span>
                )}
                {outnumbered && (
                  <span className="rounded-lg bg-bad/15 px-2.5 py-1 text-[13px] font-semibold text-bad">
                    В меньшинстве
                  </span>
                )}
              </div>
              {facts.ready.length > 0 ? (
                <p className="rounded-xl bg-bad/15 px-3 py-2 text-[13px]">
                  Было готово и не нажато: <b>{facts.ready.join(", ")}</b>
                </p>
              ) : (
                <p className="text-[13px] text-dim">
                  {facts.has.length ? "Сейв-кнопки уже были в КД или не успел нажать в контроле." : "Сейв-кнопок в инвентаре не было."}
                </p>
              )}
            </>
          )}
        </div>
      ) : (
        <p className="mt-2 text-[14px] text-dim">
          {fight ? "Ты выжил в этом эпизоде." : "Здесь никто не умер."}
        </p>
      )}
      {/* Quieter when the review already says something about this moment, but always there to ask. */}
      {fight && <FightReview key={k + from} k={k} from={from} to={Math.ceil(fight.to)} open={open} subtle={hasNote} />}
    </section>
  );
}

export default function Replay({ k, D, scene, open, onTime, help, review, advice }: Props) {
  const [win, setWin] = useState<ReplayWindow | null>(null);
  const [range, setRange] = useState({ startAt: 0, endAt: 0 });
  const [T, setT] = useState(scene.t);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(".5");
  const [deaths, setDeaths] = useState<Death[]>([]);
  const [more, setMore] = useState(false);
  const [copied, setCopied] = useState(false);
  const [redraw, setRedraw] = useState(0);
  const [namesVer, setNamesVer] = useState(0);
  const [camMode, setCamMode] = useState<CameraMode>("fight");
  const [logFilter, setLogFilter] = useState<"key" | "all">("key");
  const reduced = useReducedMotion();
  const canvas = useRef<HTMLCanvasElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const root = useRef<HTMLElement>(null);
  const cache = useRef<ReplayWindow[]>([]);
  const smoothCam = useRef<[number, number, number, number] | null>(null);
  const fights = useMemo(() => episodes(D), [D]);
  const { startAt, endAt } = range;

  const images = useMemo(
    () =>
      D.players.map((p) => {
        const image = new Image();
        image.onload = () => setRedraw((n) => n + 1);
        image.src = portrait(p.unit);
        return image;
      }),
    [D],
  );
  const background = useMemo(() => {
    const image = new Image();
    image.onload = () => setRedraw((n) => n + 1);
    image.src = MAP_IMAGE;
    return image;
  }, []);

  useEffect(() => {
    loadItemNames().then(() => {
      setNamesVer((n) => n + 1);
      setRedraw((n) => n + 1);
    });
  }, []);

  useEffect(() => {
    request<Death[]>("/deaths?key=" + k)
      .then(setDeaths)
      .catch(() => setDeaths([]));
  }, [k]);

  // The replay of a match just over is still on its way: asked again until it is here.
  const [retry, setRetry] = useState(0);
  // Load the requested moment.
  useEffect(() => {
    let stale = false;
    let later: ReturnType<typeof setTimeout>;
    const t = Math.max(0, Math.min(scene.t, D.duration));
    // A moment inside a fight opens the whole fight, standing at that moment.
    const inside = scene.until! > t ? undefined : fights.find((e) => t >= Math.min(e.from, e.open) - 2 && t <= e.until);
    const from = inside ? Math.min(t, inside.open) : scene.until! > t ? t : Math.max(0, t - 4);
    const to = Math.min(D.duration, inside ? Math.max(inside.until, Math.min(inside.to + 4, from + 50)) : scene.until! > t ? Math.min(scene.until!, t + 36) : t + 10);
    setPlaying(false);
    setError("");
    smoothCam.current = null;
    (async () => {
      let w = cache.current.find((a) => from >= a.start && to <= a.end);
      if (!w) {
        setLoading(true);
        const start = Math.max(0, Math.floor(from) - 5);
        const span = Math.min(60, Math.max(48, Math.ceil(to) - start + 4));
        const end = start + span;
        const x = await request<ReplayWindow & { pending?: boolean }>(`/api/window?key=${k}&start=${start}&end=${end}`);
        if (stale) return;
        if (x.pending) {
          setError("Повтор ещё качается и разбирается. Откроется сам, обычно через пару минут.");
          setLoading(false);
          later = setTimeout(() => setRetry((n) => n + 1), 5000);
          return;
        }
        w = { ...x, start, end };
        cache.current = [w, ...cache.current].slice(0, 3);
      }
      setRange({ startAt: from, endAt: to });
      setWin(w);
      setT(t <= from ? buildEpisode(D, w, from, to).snap : t);
      setLoading(false);
    })().catch((e) => {
      if (stale) return;
      setError("Кадры недоступны. Загрузи повтор заново. " + e.message);
      setLoading(false);
    });
    const top = root.current?.getBoundingClientRect().top ?? 0;
    if (!retry && (top < 0 || top > innerHeight * 0.4)) root.current?.scrollIntoView({ block: "start", behavior: "instant" });
    return () => {
      stale = true;
      clearTimeout(later);
    };
  }, [scene, D, k, retry]);

  const episode = useMemo(() => (win ? buildEpisode(D, win, startAt, endAt) : null), [D, win, startAt, endAt, namesVer]);
  const frame = useMemo(() => (win ? framing(D, win, startAt, endAt) : null), [D, win, startAt, endAt]);
  const casts = useMemo(
    () => (win && frame ? visibleCasts(win, 0).filter((c) => frame.show.has(c[1])) : []),
    [win, frame],
  );
  const moves = useMemo(() => (win ? carries(D, win) : []), [D, win]);
  const allRows = useMemo(
    () => (episode ? moments(D, episode.steps, episode.bands, casts, startAt, endAt, frame?.show, frame?.inFight, moves) : []),
    [D, episode, casts, startAt, endAt, frame, moves, namesVer],
  );
  const rows = useMemo(
    () => (logFilter === "all" ? allRows : allRows.filter((r) => r.kind !== "cast" || (r.key && isKeyCast(r.key)))),
    [allRows, logFilter],
  );
  const active = rows.findLastIndex((r) => r.t <= T + 0.05);
  const index = win ? sample(win.frames, T) : 0;
  const cur = win?.frames[index];
  const ready = Boolean(win && cur && !loading && !error);

  const live = useRef({ T, rate, endAt });
  live.current = { T, rate, endAt };
  useEffect(() => {
    if (!playing) return;
    let previous = performance.now();
    let handle = 0;
    const tick = (now: number) => {
      const s = live.current;
      const next = Math.min(s.endAt, s.T + Math.min(0.25, Math.max(0, now - previous) / 1000) * +s.rate);
      previous = now;
      s.T = next;
      setT(next);
      if (next >= s.endAt) return setPlaying(false);
      handle = requestAnimationFrame(tick);
    };
    handle = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(handle);
  }, [playing]);

  useEffect(() => {
    if (ready && !playing) onTime(T);
  }, [ready, playing, T]);

  useEffect(() => {
    if (!canvas.current || !win || !cur || !frame) return;
    const rect = canvas.current.getBoundingClientRect();
    const aspect = rect.height ? rect.width / rect.height : 1.4;
    const target = dynamicView(D, win, T, frame.show, camMode, aspect);
    let view: [number, number, number, number] = target;
    if (!reduced && playing && smoothCam.current && camMode !== "all") {
      const prev = smoothCam.current;
      const k = 0.14;
      view = [
        prev[0] + (target[0] - prev[0]) * k,
        prev[1] + (target[1] - prev[1]) * k,
        prev[2] + (target[2] - prev[2]) * k,
        prev[3] + (target[3] - prev[3]) * k,
      ];
    }
    smoothCam.current = view;
    drawMap(canvas.current, {
      D,
      units: reduced ? cur.units : between(cur, win.frames[index + 1], T),
      images,
      background,
      W: win,
      T,
      casts,
      show: frame.show,
      view,
      showMinimap: camMode !== "all",
      showAllHeroes: camMode === "all",
      moves,
      redraw: () => setRedraw((n) => n + 1),
    });
  }, [win, cur, T, frame, images, background, casts, redraw, camMode, playing, reduced]);

  useEffect(() => {
    const observer = new ResizeObserver(() => setRedraw((n) => n + 1));
    if (canvas.current) observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);

  // Keep the current row in view without moving the page.
  useEffect(() => {
    const box = list.current;
    const row = box?.children[active] as HTMLElement | undefined;
    if (box && row)
      box.scrollTo({ top: row.offsetTop - box.clientHeight * 0.4, behavior: reduced ? "instant" : "smooth" });
  }, [active, rows.length]);

  const seek = (t: number) => {
    if (!ready) return;
    setPlaying(false);
    setT(Math.max(startAt, Math.min(endAt, t)));
  };
  const play = () => {
    if (!ready) return;
    if (playing) return setPlaying(false);
    if (T >= endAt - 0.001) setT(startAt);
    setPlaying(true);
  };
  const keys = useRef({ seek, play, rows, T });
  keys.current = { seek, play, rows, T };
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.matches("input,select,summary,textarea") || document.querySelector("dialog[open],[data-coach]")) return;
      if (e.code === "Space" && el.matches("button,a")) return;
      const s = keys.current;
      if (e.code === "Space") s.play();
      else if (e.code === "ArrowLeft") s.seek(s.rows.findLast((r) => r.t < s.T - 0.05)?.t ?? 0);
      else if (e.code === "ArrowRight") s.seek(s.rows.find((r) => r.t > s.T + 0.05)?.t ?? Infinity);
      else return;
      e.preventDefault();
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, []);

  // A stable function, so the fight picker doesn't re-render on every playback frame.
  const opener = useRef(open);
  opener.current = open;
  const openEpisode = useMemo(() => (t: number, until?: number) => opener.current(t, until), []);

  const share = async () => {
    setPlaying(false);
    onTime(T);
    try {
      await navigator.clipboard.writeText(location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      window.prompt("Скопируй ссылку на момент", location.href);
    }
  };

  const pct = (t: number) => (100 * (t - startAt)) / Math.max(0.001, endAt - startAt);
  const mine = cur ? control(cur.flags) : null;
  const dead = cur?.flags.includes("dead");
  const row = (r: Moment, i: number) => (
    <button
      key={i}
      data-moment={r.kind}
      aria-current={i === active || undefined}
      className={
        "grid w-full grid-cols-[42px_40px_1fr] items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[14px] hover:bg-raised " +
        (i === active ? "bg-accent-soft " : "") +
        (r.t > T + 0.05 ? "opacity-55 " : "")
      }
      // A little past the cast, so its effect is already on screen.
      onClick={() => seek(r.t + (r.kind === "cast" ? 0.3 : 0))}
    >
      <time className="font-mono text-[12px] text-dim">{tm(r.t)}</time>
      <Face D={D} slot={r.who} />
      <span className="flex min-w-0 items-center gap-2">
        {r.icon && <Img src={r.icon} className="h-7 w-9 shrink-0 rounded-md object-cover" />}
        <span
          className={
            "min-w-0 truncate " +
            (r.kind === "death" ? "font-bold " + (D.players[r.target ?? r.who].ally ? "text-bad" : "text-good") : "") +
            (r.kind === "control" || r.kind === "fail" || r.kind === "move" ? "font-semibold text-bad" : "")
          }
        >
          {r.text}
        </span>
        {r.target !== undefined && (
          <>
            <span className="text-dim">→</span>
            <Face D={D} slot={r.target} />
          </>
        )}
        {r.outside && (
          <span className="shrink-0 rounded bg-raised px-1.5 py-0.5 text-[11px] font-normal text-dim">в другом месте</span>
        )}
      </span>
    </button>
  );

  return (
    <section ref={root} aria-label="Повтор эпизода" className="@container scroll-mt-20">
      <Episodes D={D} time={Math.floor(T)} open={openEpisode} />

      <div className="grid items-start gap-3 @min-[760px]:grid-cols-[minmax(0,1.7fr)_minmax(320px,1fr)]">
        <div className="min-w-0 overflow-hidden rounded-[20px] border border-line bg-[#10161b] text-white shadow-(--shadow) @min-[760px]:sticky @min-[760px]:top-4">
          <div className="relative aspect-square sm:aspect-auto sm:h-[clamp(320px,62vh,700px)]">
            <canvas id="map" ref={canvas} aria-label="Кто где был в этой драке" className="absolute inset-0 h-full w-full" />
            <div className="pointer-events-none absolute top-3 left-3 z-10 flex flex-wrap gap-1">
              {(
                [
                  ["fight", "За файтом"],
                  ["me", "За мной"],
                  ["all", "Вся карта"],
                ] as const
              ).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => {
                    smoothCam.current = null;
                    setCamMode(id);
                  }}
                  className={
                    "pointer-events-auto rounded-lg px-2.5 py-1 text-[12px] font-semibold backdrop-blur transition-colors " +
                    (camMode === id
                      ? "bg-white text-[#10161b] shadow"
                      : "bg-[#0d1419cc] text-[#d5e0e6] hover:bg-[#192630ee]")
                  }
                >
                  {name}
                </button>
              ))}
            </div>
            {(loading || error) && (
              <div id="load" className="absolute inset-0 grid place-items-center bg-[#10161bee] p-6 text-center">
                {error || (
                  <span className="flex items-center gap-3">
                    <span className="spinner" /> Читаю повтор…
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-3 px-4 py-3">
            <button
              id="play"
              aria-label={playing ? "Пауза" : "Смотреть"}
              className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-[linear-gradient(120deg,#ff9b5c,#ff6f7d)] text-[#1b1010] active:scale-95"
              disabled={!ready}
              onClick={play}
            >
              {playing ? <b className="text-[15px]">❚❚</b> : <Icon name="play" size={18} fill />}
            </button>
            <div className="min-w-0 flex-1">
              <div className="relative h-7">
                <div className="absolute inset-x-0 inset-y-2 overflow-hidden rounded bg-[#44585f]">
                  {episode?.bands.map((b, i) => (
                    <i
                      key={i}
                      title={b.name}
                      className="absolute h-full"
                      style={{ left: pct(b.from) + "%", width: pct(b.to) - pct(b.from) + "%", background: b.color }}
                    />
                  ))}
                </div>
                {deathsIn(D, startAt, endAt).map((d) => (
                  <i
                    key={d.slot + "-" + d.t}
                    title={killText(D, d)}
                    className={"absolute top-0 h-2 w-1 rounded " + (D.players[d.slot].ally ? "bg-bad" : "bg-good")}
                    style={{ left: pct(d.t) + "%" }}
                  />
                ))}
                <input
                  id="seek"
                  type="range"
                  aria-label="Время внутри эпизода"
                  aria-valuetext={tm(T, true)}
                  className="seek absolute inset-0"
                  step="0.001"
                  min={startAt}
                  max={endAt}
                  value={T}
                  disabled={!ready}
                  onChange={(e) => seek(+e.target.value)}
                />
              </div>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-[13px] text-[#a9bac4]">
                <span>
                  <strong id="clock" className="text-[17px] text-white">
                    {tm(T)}
                  </strong>{" "}
                  из {tm(startAt)}-{tm(endAt)}
                </span>
                <span id="me">
                  {!cur ? "" : dead ? "Ты мёртв" : `Ты: ${cur.hp} HP, ${cur.mana} маны`}
                  {mine && !dead && (
                    <b className="ml-2 rounded-md px-1.5 text-[#16110f] uppercase" style={{ background: mine.color }}>
                      {mine.name}
                    </b>
                  )}
                  {!dead && moves.some((m) => T >= m.t && T <= m.end) && (
                    <b className="ml-1 rounded-md bg-[#ffb347] px-1.5 text-[#16110f] uppercase">Тащат</b>
                  )}
                </span>
              </div>
              {episode && episode.bands.length > 0 && (
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-[#9cb0bc]">
                  <span className="flex items-center gap-1">
                    <i className="inline-block h-2 w-2 rounded-sm bg-[#ff8a72]" /> стан / контроль
                  </span>
                  <span className="flex items-center gap-1">
                    <i className="inline-block h-2 w-2 rounded-sm bg-[#c58bff]" /> сайленс
                  </span>
                  <span className="flex items-center gap-1">
                    <i className="inline-block h-2 w-2 rounded-sm bg-[#f5cf63]" /> рут / дизарм
                  </span>
                  <span className="flex items-center gap-1">
                    <i className="inline-block h-2 w-2 rounded-sm bg-[#9d96b8]" /> мёртв
                  </span>
                </div>
              )}
            </div>
            <select
              id="rate"
              aria-label="Скорость"
              value={rate}
              onChange={(e) => setRate(e.target.value)}
              className="shrink-0 rounded-lg bg-[#1d2a31] px-2 py-2 text-[13px]"
            >
              <option value=".25">0,25×</option>
              <option value=".5">0,5×</option>
              <option value="1">1×</option>
              <option value="2">2×</option>
            </select>
          </div>
        </div>

        <div className="grid min-w-0 gap-3">
          {hasReviewNote(review, scene.t, scene.until) ? (
            <ReviewNote text={review!} at={scene.t} until={scene.until} score={D.score} open={openEpisode} />
          ) : (
            <AdviceNote messages={advice} at={T} open={openEpisode} />
          )}
          {ready && (
            <Summary
              k={k}
              D={D}
              fight={episodeAt(fights, startAt, endAt)}
              deaths={deaths}
              hasNote={hasReviewText(review, scene.t, scene.until)}
              open={openEpisode}
            />
          )}

          <section className="card p-2" aria-label="Что произошло">
            <div className="flex items-center justify-between gap-2 px-2 pt-1 pb-2">
              <h3 className="font-semibold">Что произошло</h3>
              <div className="flex rounded-lg bg-raised p-0.5 text-[12px]">
                <button
                  type="button"
                  onClick={() => setLogFilter("key")}
                  className={
                    "rounded-md px-2 py-0.5 font-medium transition-colors " +
                    (logFilter === "key" ? "bg-card text-ink shadow-sm" : "text-dim hover:text-ink")
                  }
                >
                  Главное
                </button>
                <button
                  type="button"
                  onClick={() => setLogFilter("all")}
                  className={
                    "rounded-md px-2 py-0.5 font-medium transition-colors " +
                    (logFilter === "all" ? "bg-card text-ink shadow-sm" : "text-dim hover:text-ink")
                  }
                >
                  Все ({allRows.length})
                </button>
              </div>
            </div>
            <div id="moments" ref={list} className="relative max-h-[42vh] overflow-auto">
              {rows.map(row)}
              {ready && !rows.length && (
                <p className="px-2 py-2 text-[14px] text-dim">
                  {logFilter === "key" && allRows.length
                    ? "Ключевых кастов нет. Переключи на «Все», чтобы увидеть все нажатия."
                    : "Здесь никто ничего не прожимал."}
                </p>
              )}
            </div>
            {ready && !win!.casts && (
              <p className="px-2 pt-2 text-[13px] text-dim">
                Чужие прожатия для этого матча не собраны: исходный повтор уже удалён или ещё обрабатывается.
              </p>
            )}
          </section>

          <details id="more" className="card p-4" onToggle={(e) => setMore(e.currentTarget.open)}>
            <summary className="font-semibold">Что ты мог нажать в эту секунду</summary>
            <div id="buttons" className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-2">
              {more &&
                cur &&
                Object.entries(cur.buttons).map(([id, [state, cd, mana]]) => (
                  <div key={id} className={"flex items-center gap-2 rounded-xl bg-raised p-2 " + (state === "possible" ? "" : "opacity-60")}>
                    <Img src={buttonIcon(D, id)} className="h-8 w-10 shrink-0 rounded-md object-cover" />
                    <div className="min-w-0">
                      <b className="block truncate text-[13px]">{label(D, id)}</b>
                      <small className={"block text-[12px] " + (state === "possible" ? "text-good" : "text-bad")}>
                        {state === "blocked"
                          ? STATES[hard(cur.flags) || state]
                          : state === "cd"
                            ? "Ещё " + Math.ceil(cd) + " " + plural(Math.ceil(cd), "секунда", "секунды", "секунд")
                            : state === "mana"
                              ? "Нужно " + mana + " маны"
                              : STATES[state]}
                      </small>
                    </div>
                  </div>
                ))}
            </div>
          </details>
        </div>
      </div>

      <div className="flex justify-between gap-3 py-4 text-[14px]">
        <button className="time" onClick={help}>
          Как читать карту
        </button>
        <button id="share" className="time" onClick={share}>
          {copied ? "Ссылка скопирована" : "Ссылка на момент"}
        </button>
      </div>
    </section>
  );
}
