"use client";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { request, type ChatMessage, type Game, type Report, type Status } from "@/lib/api";
import { episodes } from "@/lib/episodes";
import Advice from "./Advice";
import Coach from "./Coach";
import { Help, Import, Profile, historyText } from "./Dialogs";
import Economy from "./Economy";
import Live from "./Live";
import MatchHeader, { TABS, type View } from "./MatchHeader";
import Mistakes from "./Mistakes";
import Players from "./Players";
import Replay, { type Scene } from "./Replay";
import Review from "./Review";
import Sidebar, { Logo } from "./Sidebar";
import Verdict from "./Verdict";
import { Icon } from "./ui";

/** Where the replay opens when nothing was picked: a player death in the costliest swing, else the best fight or death episode. */
const startMoment = (D: Report) => {
  const sw = D.swings[0];
  if (sw) {
    const t = sw.minute * 60;
    const death = D.players[D.player].dead.find(([u]) => u >= t - 120 && u < t);
    if (death) return Math.max(0, death[0] - 5);
  }
  const list = episodes(D);
  if (list.length) {
    if (sw) {
      const center = sw.minute * 60 - 60;
      const near = list
        .filter((e) => Math.abs((e.from + e.to) / 2 - center) <= 180 && (e.died || e.lost.length > e.killed.length))
        .sort(
          (a, b) =>
            Number(b.died) - Number(a.died) ||
            Math.abs((a.from + a.to) / 2 - center) - Math.abs((b.from + b.to) / 2 - center),
        );
      if (near[0]) return near[0].open;
    }
    const ranked = [...list].sort(
      (a, b) =>
        Number(b.died && b.lost.length > b.killed.length) - Number(a.died && a.lost.length > a.killed.length) ||
        Number(b.died) - Number(a.died) ||
        Number(b.lost.length > b.killed.length) - Number(a.lost.length > a.killed.length) ||
        Math.abs(b.gold) - Math.abs(a.gold) ||
        b.lost.length + b.killed.length - (a.lost.length + a.killed.length),
    );
    return ranked[0].open;
  }
  return Math.max(0, (sw?.minute || 2) * 60 - 120);
};
const query = () => new URLSearchParams(location.search);
const viewOf = (q: URLSearchParams): View => {
  const v = q.get("view") || (q.has("t") ? "watch" : "analysis");
  return TABS.find(([id]) => id === v)?.[0] ?? "analysis";
};
const url = (key: string, view: View, t: number) =>
  "?key=" + key + (view === "watch" ? "&t=" + t.toFixed(3) : view === "analysis" ? "" : "&view=" + view);

export default function App() {
  const [games, setGames] = useState<Game[] | null>(null);
  const [match, setMatch] = useState<{ key: string; D: Report } | null>(null);
  const [view, setView] = useState<View>("analysis");
  const [scene, setScene] = useState<Scene>({ t: 0, n: 0 });
  const [status, setStatus] = useState<Status | null>(null);
  const [advice, setAdvice] = useState<ChatMessage[]>([]);
  const [autoReview, setAutoReview] = useState(0);
  const [toast, setToast] = useState<{ text: string; busy?: boolean } | null>(null);
  const [dialog, setDialog] = useState<"import" | "profile" | "help" | null>(null);
  const [coach, setCoach] = useState(false);
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setMenu(false);
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, []);
  const [live, setLive] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const key = match?.key ?? "";
  const D = match?.D;
  useEffect(() => {
    document.title = (live ? "В игре" : D ? D.players[D.player].hero : "") + (live || D ? " · " : "") + "Dota Coach";
  }, [live, D]);
  const time = useRef(0);
  const current = useRef({ key, view });
  current.current = { key, view };
  const turn = useRef(0);
  const imports = useRef(0);
  const count = useRef(-1);
  const scenes = useRef(0);

  const show = (text: string, busy = false) => setToast(text ? { text, busy } : null);
  useEffect(() => {
    if (!toast || toast.busy) return;
    const timer = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(timer);
  }, [toast]);

  const library = async () => {
    const list = await request<Game[]>("/api/library");
    list.sort((a, b) => b.start - a.start || Number(b.reviewed) - Number(a.reviewed));
    setGames(list);
    return list;
  };

  const openGame = async (k: string, mode: "push" | "replace" | "none" = "push", initial = false, targetView?: View) => {
    setMenu(false);
    const n = ++turn.current;
    try {
      const [report, liveData] = await Promise.all([
        request<Report>("/api/report?key=" + encodeURIComponent(k)),
        request<{ messages: ChatMessage[] }>("/live/history?key=" + encodeURIComponent(k)).catch(() => ({ messages: [] })),
      ]);
      if (n !== turn.current) return;
      const q = query();
      const picked = targetView ?? (initial ? viewOf(q) : "analysis");
      const next: View = picked === "advice" && !liveData.messages.length ? "analysis" : picked;
      const t = initial && q.has("t") ? +q.get("t")! || 0 : startMoment(report);
      time.current = t;
      setAdvice(liveData.messages);
      setAutoReview(0);
      setMatch({ key: k, D: report });
      setView(next);
      setScene({ t, n: ++scenes.current });
      if (mode !== "none") history[mode === "push" ? "pushState" : "replaceState"](null, "", url(k, next, t));
      scrollTo(0, 0);
    } catch (e) {
      show((e as Error).message);
    }
  };

  const tab = (next: View) => {
    if (!key || next === view) return;
    setView(next);
    if (next === "watch") setScene({ t: time.current, n: ++scenes.current });
    else scrollTo(0, 0);
    history.pushState(null, "", url(key, next, time.current));
  };

  const open = (t: number, until?: number) => {
    time.current = t;
    setScene({ t, until, n: ++scenes.current });
    if (view !== "watch") history.pushState(null, "", url(key, "watch", t));
    setView("watch");
  };

  const personal = async (op: "status" | "sync" | "login" | "logout" | "analyze" = "status") => {
    const k = current.current.key;
    try {
      const r = await request<Status>("/personal/" + op + "?key=" + k, op !== "status");
      if (k !== current.current.key) return;
      setStatus(r);
      if (r.auto_count !== count.current) {
        const first = count.current === -1;
        count.current = r.auto_count;
        if (!first) {
          const list = await library();
          if (!current.current.key && list.length) openGame(list[0].key);
        }
      }
    } catch (e) {
      show((e as Error).message);
    }
  };

  useEffect(() => {
    const q = query();
    const steam = q.get("steam");
    if (steam)
      show(steam === "ok" ? "Steam подтвердил твой профиль." : "Steam не подтвердил нужный аккаунт. Попробуй войти снова.");
    if (location.hash === "#profile") setDialog("profile");
    const inGame = q.has("live");
    setLive(inGame);
    library()
      .then((list) => {
        // With ?live the match loads quietly, so the URL stays.
        if (list.length)
          openGame(list.find((g) => g.key === q.get("key"))?.key || list[0].key, inGame ? "none" : "replace", true);
        else personal();
      })
      .catch((e) => show(e.message));
    const back = () => {
      const q = query();
      setLive(q.has("live"));
      if (q.has("live")) return;
      const k = q.get("key") || current.current.key;
      if (k !== current.current.key) return void openGame(k, "none", true);
      const next = viewOf(q);
      if (next === "watch") {
        time.current = +q.get("t")! || 0;
        setScene({ t: time.current, n: ++scenes.current });
      }
      setView(next);
    };
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);

  // A finished review and new imports appear without a reload.
  useEffect(() => {
    if (!key) return;
    setStatus((s) => (s ? { ...s, ai: undefined } : s));
    personal();
  }, [key]);
  useEffect(() => {
    // Not during a game: the live page asks for what it needs itself.
    const timer = setInterval(() => !document.hidden && !new URLSearchParams(location.search).has("live") && personal(), 4000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (status?.ai?.state === "ready") library().catch(() => {});
  }, [status?.ai?.state]);

  const onTime = (t: number) => {
    time.current = t;
    if (current.current.view === "watch") history.replaceState(null, "", url(current.current.key, "watch", t));
  };

  const add = async (id: string | number, player: string) => {
    const n = ++imports.current;
    try {
      show("Скачиваю и разбираю матч " + id + "… Можно продолжать смотреть повтор.", true);
      for (;;) {
        const x = await request<{ key?: string }>(
          "/api/import?id=" + id + "&player=" + encodeURIComponent(player),
          true,
        );
        if (n !== imports.current) return;
        if (x.key) {
          await library();
          show("");
          setLive(false);
          return openGame(x.key);
        }
        await new Promise((r) => setTimeout(r, 2200));
      }
    } catch (e) {
      await library().catch(() => {});
      show((e as Error).message);
    }
  };

  const remove = async () => {
    const name = D!.players[D!.player].hero + " № " + D!.id;
    if (!confirm("Удалить матч " + name + "? Пропадут повтор, разбор и чат по нему.")) return;
    try {
      await request("/personal/delete?key=" + key, true);
      // Start over: every screen, the chat included, was showing the deleted match.
      location.replace("/");
    } catch (e) {
      show((e as Error).message);
    }
  };

  /** Asks the server to read Steam's list again now and waits until it has. */
  const refresh = async () => {
    setRefreshing(true);
    show("Проверяю новые матчи…", true);
    try {
      let r = await request<Status>("/personal/sync", true);
      const before = r.checked;
      // Read less than ten seconds ago: the server won't ask again, there is nothing to wait for.
      const fresh = Date.now() / 1000 - before < 10;
      for (let i = 0; !fresh && r.checked === before && i < 20; i++) {
        await new Promise((done) => setTimeout(done, 1500));
        r = await request<Status>("/personal/status");
      }
      // The download of a new match starts right after the list is read.
      await new Promise((done) => setTimeout(done, 2500));
      r = await request<Status>("/personal/status");
      await library();
      show(r.importing ? "Загружаю матч " + r.importing + ", сейчас появится" : r.problem || "Список обновлён");
    } catch (e) {
      show((e as Error).message);
    }
    setRefreshing(false);
  };

  const sidebar = (
    <Sidebar
      name={status?.name}
      avatar={status?.avatar}
      games={games}
      current={key}
      importing={status?.importing ?? null}
      pick={(k) => (setLive(false), openGame(k))}
      live={live}
      refresh={refresh}
      refreshing={refreshing}
      goLive={() => {
        setMenu(false);
        setCoach(false);
        if (live) return;
        setLive(true);
        history.pushState(null, "", "?live");
        scrollTo(0, 0);
      }}
      add={() => (setMenu(false), setDialog("import"))}
      profile={() => (setMenu(false), setDialog("profile"), personal())}
    />
  );

  return (
    <>
      <div className={"ambient" + (view === "watch" || live ? " still" : "")} aria-hidden="true">
        <i
          style={
            D
              ? { background: `radial-gradient(closest-side, color-mix(in srgb, var(--${D.won ? "good" : "bad"}) 17%, transparent), transparent)` }
              : undefined
          }
        />
        <i />
      </div>

      <aside className="fixed top-0 bottom-0 left-0 z-20 hidden w-[284px] border-r border-line bg-side lg:block">
        {sidebar}
      </aside>

      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-line bg-side/90 px-4 py-2.5 backdrop-blur lg:hidden">
        <button
          id="menu"
          className="grid h-10 w-10 place-items-center rounded-xl border border-line"
          aria-label="Мои матчи"
          onClick={() => setMenu(true)}
        >
          <Icon name="menu" />
        </button>
        <Logo />
        {/* One tap to what is needed next: the coach on a match, the game help elsewhere. */}
        {D && !live ? (
          <button
            id="ask"
            className="grid h-10 w-10 place-items-center rounded-xl bg-[linear-gradient(120deg,#4d74f0,#7c5cf0)] text-white"
            aria-label="Спросить тренера"
            onClick={() => setCoach(true)}
          >
            <Icon name="chat" />
          </button>
        ) : (
          <span className="w-10" />
        )}
      </div>

      <AnimatePresence>
        {menu && (
          <>
            <motion.div
              className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm lg:hidden"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setMenu(false)}
            />
            <motion.aside
              className="fixed top-0 bottom-0 left-0 z-50 w-[300px] max-w-[88vw] bg-side lg:hidden"
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              exit={{ x: "-100%" }}
              transition={{ type: "spring", stiffness: 340, damping: 36 }}
            >
              <button
                className="absolute top-4 right-3 z-10 grid h-10 w-10 place-items-center rounded-xl text-dim hover:bg-raised"
                aria-label="Закрыть меню"
                onClick={() => setMenu(false)}
              >
                <Icon name="close" />
              </button>
              {sidebar}
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <main
        className={
          "relative z-10 px-4 pt-5 pb-24 transition-[padding] duration-300 sm:px-7 lg:pl-[312px] " +
          (coach ? "xl:pr-[408px] 2xl:pr-[458px]" : "")
        }
      >
        <div className="mx-auto max-w-[1320px]">
          {live ? (
            <Live
              review={async (k) => {
                setLive(false);
                await library().catch(() => {});
                await openGame(k);
                setCoach(true);
              }}
              openAdvice={async (k) => {
                setLive(false);
                await library().catch(() => {});
                await openGame(k, "push", false, "advice");
              }}
            />
          ) : D ? (
            <>
              <MatchHeader
                D={D}
                view={view}
                tab={tab}
                ask={() => setCoach(true)}
                asked={coach}
                other={games?.find((g) => g.key === key)?.other}
                hasAdvice={advice.length > 0}
                remove={remove}
              />
              <motion.div
                key={key + view}
                initial={{ opacity: 0, y: 14 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.3, ease: [0.2, 0.8, 0.2, 1] }}
              >
                {view === "analysis" && (
                  <Review
                    k={key}
                    D={D}
                    status={status}
                    open={open}
                    analyze={() => personal("analyze")}
                    settings={() => setDialog("profile")}
                  />
                )}
                {view === "mistakes" && (
                  <Mistakes
                    key={key}
                    k={key}
                    review={status?.ai?.state === "ready" ? status.ai.text : undefined}
                    open={open}
                  />
                )}
                {view === "verdict" && <Verdict key={key} k={key} D={D} open={open} />}
                {view === "watch" && (
                  <Replay
                    key={key}
                    k={key}
                    D={D}
                    scene={scene}
                    open={open}
                    onTime={onTime}
                    help={() => setDialog("help")}
                    review={status?.ai?.state === "ready" ? status.ai.text : undefined}
                    advice={advice}
                  />
                )}
                {view === "why" && <Economy key={key} k={key} D={D} open={open} />}
                {view === "blame" && <Players key={key} k={key} D={D} open={open} review={(hero) => (add(D.id, hero), scrollTo(0, 0))} />}
                {view === "advice" && (
                  <Advice
                    messages={advice}
                    open={open}
                    review={() => {
                      setCoach(true);
                      setAutoReview((n) => n + 1);
                    }}
                  />
                )}
              </motion.div>
            </>
          ) : games && !games.length ? (
            <div id="empty" className="py-[14vh] text-center">
              <h2 className="text-2xl font-bold">Добавь первую игру</h2>
              <p className="mx-auto my-4 max-w-[520px] text-dim">{historyText(status)}</p>
              <div className="flex flex-wrap justify-center gap-3">
                <button className="btn btn-primary" onClick={() => setDialog("import")}>
                  Добавить по ID
                </button>
                <button className="btn" onClick={() => setDialog("profile")}>
                  Настроить профиль
                </button>
              </div>
            </div>
          ) : (
            <div className="grid gap-4">
              <div className="skeleton h-[84px] w-[320px] max-w-full" />
              <div className="skeleton h-[90px]" />
              <div className="skeleton h-[360px]" />
            </div>
          )}
        </div>
      </main>

      <AnimatePresence>
        {D && coach && (
          <Coach
            k={key}
            hero={D.players[D.player].hero}
            time={() => (current.current.view === "watch" ? time.current : undefined)}
            open={(t) => {
              open(t);
              // From this width the map stays in sight next to the chat, so the answer can be read while watching.
              if (window.innerWidth < 1280) setCoach(false);
            }}
            close={() => {
              setCoach(false);
              setAutoReview(0);
            }}
            autoReview={autoReview}
            onAutoReview={() => setAutoReview(0)}
          />
        )}
      </AnimatePresence>

      <AnimatePresence>
        {toast && (
          <motion.div
            id="status"
            role="status"
            initial={{ opacity: 0, y: 30, x: "-50%" }}
            animate={{ opacity: 1, y: 0, x: "-50%" }}
            exit={{ opacity: 0, y: 30, x: "-50%" }}
            className="card fixed bottom-20 left-1/2 z-50 flex w-max max-w-[92vw] items-center gap-3 px-4 py-3 text-[14px] shadow-(--shadow)"
          >
            {toast.busy && <span className="spinner" />}
            {toast.text}
          </motion.div>
        )}
      </AnimatePresence>

      {dialog === "import" && <Import close={() => setDialog(null)} add={add} />}
      {dialog === "profile" && (
        <Profile status={status} close={() => setDialog(null)} call={(op) => personal(op)} onModel={() => personal()} />
      )}
      {dialog === "help" && <Help close={() => setDialog(null)} />}
    </>
  );
}
