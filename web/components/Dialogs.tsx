"use client";
import { useEffect, useRef } from "react";
import type { Status } from "@/lib/api";
import { Icon } from "./ui";

function Dialog({ title, close, children }: { title: string; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
    // Focus the window itself, so the close button doesn't open with a focus ring.
    ref.current?.focus();
  }, []);
  return (
    <dialog ref={ref} tabIndex={-1} onClose={close} onClick={(e) => e.target === ref.current && ref.current.close()}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-xl font-bold">{title}</h2>
        <button
          className="close grid h-10 w-10 place-items-center rounded-xl text-dim transition-colors hover:bg-raised hover:text-ink"
          aria-label="Закрыть"
          onClick={() => ref.current?.close()}
        >
          <Icon name="close" />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Import({ close, add }: { close: () => void; add: (id: string, player: string) => void }) {
  return (
    <Dialog title="Добавить матч" close={close}>
      <form
        className="grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          close();
          add(String(data.get("mid")), String(data.get("player")).trim());
        }}
      >
        <label className="grid gap-1.5">
          ID матча
          <input name="mid" className="field" inputMode="numeric" pattern="[0-9]{1,12}" required autoComplete="off" />
        </label>
        <details>
          <summary>Игра другого игрока</summary>
          <label className="mt-2 grid gap-1.5">
            Герой или ник
            <input name="player" className="field" maxLength={80} placeholder="Пусто: твой герой" />
          </label>
        </details>
        <button className="btn btn-primary">Загрузить повтор</button>
      </form>
    </Dialog>
  );
}

export const historyText = (r: Status | null) =>
  !r || r.profile === null
    ? "Проверяю историю…"
    : r.profile === -1
      ? "OpenDota не отвечает. Повторим автоматически."
      : r.private && !r.profile
        ? "OpenDota не видит историю. Для автоматической загрузки включи в Dota 2 «Общедоступная история матчей» и нажми «Обновить». Матчи станут видны и другим сервисам."
        : r.profile
          ? "Доступно последних игр: " + r.profile + ". Проверяю каждые 15 минут."
          : "OpenDota пока не вернула матчи. Можно добавить игру по ID.";

export function Profile({
  status,
  close,
  call,
}: {
  status: Status | null;
  close: () => void;
  call: (op: "sync" | "login" | "logout") => void;
}) {
  const d = status?.device;
  const viaGate = typeof document !== "undefined" && /(?:^|;\s*)gate=1(?:;|$)/.test(document.cookie);
  return (
    <Dialog title={status?.name ?? "Профиль"} close={close}>
      <p className="text-[14px] text-dim">Dota ID {status?.account}</p>

      <section className="mt-4 border-t border-line pt-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold">История матчей</h3>
          <button className="time" onClick={() => call("sync")}>
            Обновить
          </button>
        </div>
        <p id="history" className="my-2 text-[15px]">
          {historyText(status)} {status?.problem}
        </p>
        {status?.verified ? (
          <p className="text-good">Профиль подтверждён в Steam</p>
        ) : (
          <a id="steam" className="btn" href="/steam/start">
            Подтвердить профиль через Steam
          </a>
        )}
        <p className="mt-2 text-[13px] text-dim">
          Вход в Steam подтверждает твой ID. Для автоимпорта нужен открытый доступ к истории Dota 2. Иначе можно добавлять
          матчи вручную, не меняя приватность.
        </p>
      </section>

      {!viaGate && (
        <section className="mt-4 border-t border-line pt-4">
          <h3 className="mb-2 font-semibold">ChatGPT для разбора матча</h3>
          {d?.state === "ready" ? (
            <>
              <p className="mb-3 text-good">Codex подключён. Разбор запускается только по кнопке.</p>
              <button className="btn" onClick={() => call("logout")}>
                Выйти из ChatGPT
              </button>
            </>
          ) : d?.state === "starting" ? (
            <p className="flex items-center gap-3">
              <span className="spinner" /> Получаю код…
            </p>
          ) : d?.state === "code" ? (
            <>
              <p>Подтверди свой вход на сервере Dota Coach. Используй код только если сам начал подключение.</p>
              <div className="my-3 font-mono text-2xl font-bold tracking-widest">{d.code}</div>
              <a className="btn btn-primary" target="_blank" rel="noopener" href="https://auth.openai.com/codex/device">
                Открыть ChatGPT
              </a>
              <p className="mt-3 text-[13px] text-dim">
                Если вход по коду отключён, разреши его в настройках безопасности ChatGPT. Вернись сюда после подтверждения.
              </p>
            </>
          ) : (
            <>
              <p className="mb-3">
                {d?.state === "error" ? "Вход не завершён. Попробуй ещё раз. " : ""}
                Войди один раз на этом сервере. Разбор использует лимиты твоего тарифа.
              </p>
              <button className="btn btn-primary" onClick={() => call("login")}>
                Войти в ChatGPT
              </button>
            </>
          )}
        </section>
      )}

      {viaGate && (
        <section className="mt-4 border-t border-line pt-4">
          <a className="btn" href="/auth/logout">
            Выйти
          </a>
        </section>
      )}
    </Dialog>
  );
}

export function Help({ close }: { close: () => void }) {
  return (
    <Dialog title="Как читать карту" close={close}>
      <div className="grid gap-3 text-[15px]">
        <p>
          На карте только участники эпизода. Зелёная рамка у твоей команды, красная у врагов, «ТЫ» это твой герой.
          Бледного врага твоя команда в этот момент не видела. Серый портрет с крестом: где герой погиб. «Вся карта»
          показывает всех, мини-карта в углу тоже, квадрат на ней это то, что сейчас на экране.
        </p>
        <p>
          Под портретом здоровье, светлая часть потеряна за последнюю секунду, ниже подписано СТАН, САЙЛ, МУТ или РУТ.
          Хвост за героем это откуда он пришёл. Над героем всплывает то, что он прожал. Радиусы эффектов
          приблизительные, иллюзии не показаны.
        </p>
        <p>
          Стрелка это удар: от кого к кому, цвет по стороне того, кто бьёт. Число у героя это сколько урона он получил
          от героев за последнюю секунду. Крипы, башни и призывы подписаны у того, кого они бьют. В левом нижнем углу кто кого убил.
        </p>
        <p>
          Пробел запускает повтор, стрелки прыгают между событиями. Строка в «Что произошло» открывает свой момент, а
          клик по линии матча под выбором драки открывает любую секунду.
        </p>
      </div>
    </Dialog>
  );
}
