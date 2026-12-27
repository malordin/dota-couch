"""The advice given in past games, listed for the live page."""

import json, time

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

import chat
from gsi import valid_match
from replay import DATA, listed, own


def _listed_reports():
    """Imported listed reports indexed by match id, preferring the player's own hero."""
    found = {}
    for file in DATA.glob("*.report"):
        if not listed(file.stem):
            continue
        try:
            d = json.loads(file.read_text())
            mid = str(d["id"])
            me = d["players"][d["player"]]
            info = dict(
                key=file.stem,
                hero=me["hero"],
                unit=me["unit"],
                won=d["won"],
                start=d.get("start") or 0,
                duration=d.get("duration") or 0,
                own=own(file.stem),
            )
        except (OSError, ValueError, KeyError, IndexError):
            continue
        if mid not in found or (info["own"] and not found[mid]["own"]):
            found[mid] = info
    return found


def _exchanges(messages):
    return len(chat._group_exchanges(messages))


def _unfiled_leftovers(reports):
    """Unfiled exchanges that do not fall into any imported match's time window."""
    unfiled = chat._read_live(DATA / "unfiled.live")["messages"]
    if not unfiled:
        return []
    windows = [
        (r["start"] - 600, r["start"] + r["duration"] + 600)
        for r in reports.values()
        if isinstance(r["start"], (int, float)) and r["start"] > 0
    ]
    left = []
    for group in chat._group_exchanges(unfiled):
        at = chat._exchange_at(group)
        if at is not None and any(lo <= at <= hi for lo, hi in windows):
            continue
        left.extend(group)
    return left


def history_list():
    """Past games that have live advice, newest first."""
    reports = _listed_reports()
    seen_ids = set()
    items = []

    def add_item(mid, messages, fallback_time):
        if not messages:
            return
        rep = reports.get(mid)
        times = [m["at"] for m in messages if isinstance(m.get("at"), (int, float))]
        date = int(rep["start"]) if rep and rep["start"] else (int(max(times)) if times else int(fallback_time))
        items.append(
            dict(
                match=mid,
                date=date,
                hero=rep["hero"] if rep else None,
                unit=rep["unit"] if rep else None,
                won=rep["won"] if rep else None,
                exchanges=_exchanges(messages),
                key=rep["key"] if rep else None,
            )
        )

    for file in DATA.glob("*.live"):
        mid = valid_match(file.stem)
        if not mid:
            continue
        seen_ids.add(mid)
        rep = reports.get(mid)
        messages = chat.played(rep["key"])["messages"] if rep else chat._read_live(file)["messages"]
        add_item(mid, messages, file.stat().st_mtime)

    for mid, rep in reports.items():
        if mid in seen_ids:
            continue
        messages = chat.played(rep["key"])["messages"]
        if messages:
            add_item(mid, messages, rep["start"])

    leftovers = _unfiled_leftovers(reports)
    if leftovers:
        times = [m["at"] for m in leftovers if isinstance(m.get("at"), (int, float))]
        mtime = (DATA / "unfiled.live").stat().st_mtime if (DATA / "unfiled.live").exists() else time.time()
        items.append(
            dict(
                match="unfiled",
                date=int(max(times)) if times else int(mtime),
                hero=None,
                unit=None,
                won=None,
                exchanges=_exchanges(leftovers),
                key=None,
            )
        )

    items.sort(key=lambda x: x["date"], reverse=True)
    return items


async def history_route(req):
    key = req.query_params.get("key", "")
    match = req.query_params.get("match", "")
    if key:
        if not chat.key_ok(key):
            return JSONResponse({"error": "Матч не найден"}, 400)
        data = await run_in_threadpool(chat.played, key)
        return JSONResponse({"messages": data["messages"]}, headers={"Cache-Control": "no-store"})
    if match:
        if match == "unfiled":
            messages = await run_in_threadpool(lambda: _unfiled_leftovers(_listed_reports()))
            return JSONResponse({"messages": messages}, headers={"Cache-Control": "no-store"})
        mid = valid_match(match)
        if not mid:
            return JSONResponse({"error": "Неверный ID матча"}, 400)

        def load_match():
            rep = _listed_reports().get(mid)
            return chat.played(rep["key"])["messages"] if rep else chat._read_live(DATA / f"{mid}.live")["messages"]

        return JSONResponse({"messages": await run_in_threadpool(load_match)}, headers={"Cache-Control": "no-store"})
    return JSONResponse(await run_in_threadpool(history_list), headers={"Cache-Control": "no-store"})
