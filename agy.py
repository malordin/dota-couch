"""Antigravity CLI (agy) backend for the owner's Gemini 4 neon model switcher."""

import asyncio
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

import dota
from replay import DATA, store

AGY_BIN = "agy"
MODEL = os.getenv("AGY_MODEL", "gemini-4-neon-medium")
HOME = Path(os.getenv("AGY_HOME", "/agy"))
STATE = DATA / "model.json"
# Asking agy takes seconds and the answers change slowly: the settings page must not do it on every visit.
FRESH_FOR = 900
LOGIN_COMMAND = "docker compose exec -e HOME=/agy coach agy login --no-browser"

MATCH_TOOLS = (*dota.TOOLS, "replay_window", "turning_points", "analyze_match", "inspect_fight")
ALL_DOTA_TOOLS = (*MATCH_TOOLS, "request_parse")
# Refused outright. Everything else outside the work folder is refused too, as nobody can approve it.
DENY_PATHS = (
    "/data", "/codex", "/app", "/proc", "/etc", "/home", "/root", "/run", "/var", "/activity",
    "/sys", "/dev", "/usr", "/opt", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/mnt", "/media", "/srv",
)
# agy reads its tool descriptions from its own HOME, so only the sensitive part of it is denied.
SECRETS = (
    ".gemini/antigravity-cli/antigravity-oauth-token",
    ".gemini/antigravity-cli/antigravity-oauth-token-unified",
    ".gemini/antigravity-cli/antigravity-oauth-token-unified-session",
    ".gemini/antigravity-cli/conversations",
    ".gemini/oauth_creds.json",
)
TRANSIENT_DIRS = (
    "conversations",
    "brain",
    "annotations",
    "implicit",
    "cache",
    "log",
    "crashes",
    "media_cas",
    "presence",
    "updater",
)
CID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")

_auth_lock = threading.Lock()
_auth_cache = {"at": 0.0, "ok": False}
_usage_lock = threading.Lock()
_usage_cache = {"at": 0.0, "data": None}


def enabled():
    return os.getenv("AGY", "").strip().lower() in ("1", "true", "yes")


# ChatGPT ran out of its window: Gemini stands in until it resets, the choice made in the profile stays as it was.
spent = {"until": 0.0}


def ran_out(error):
    """True when ChatGPT refused for its limit and Gemini can take the same question, as it then does until the reset."""
    if "usage limit" not in str(error).lower() or not enabled() or not signed_in():
        return False
    now = time.time()
    try:
        from coach import read_limits  # coach imports this module

        resets = [w["resetsAt"] for w in read_limits()["windows"] if w["used"] >= 100]
    except Exception:
        resets = []
    spent["until"] = max((at for at in resets if at > now), default=now + 1800)
    logging.getLogger("coach").warning("лимит ChatGPT кончился, ещё %d мин отвечает Gemini", (spent["until"] - now) // 60)
    return True


def provider():
    if not enabled():
        return "astra"
    if time.time() < spent["until"]:
        return "gemini"
    try:
        data = json.loads(STATE.read_text())
        if isinstance(data, dict) and data.get("provider") == "gemini":
            return "gemini"
    except (OSError, ValueError):
        pass
    return "astra"


def use_gemini():
    return provider() == "gemini"


def environment(work=None):
    env = {
        **os.environ,
        "HOME": str(HOME),
        "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
        "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1",
        "XDG_CACHE_HOME": str(Path(work) / "cache") if work else "/tmp/agy-cache",
    }
    env.pop("XDG_CONFIG_HOME", None)
    if work:
        env["TMPDIR"] = str(work)
    return env


def _covers(parent, child):
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def settings_for(work=None, tools=(), allow_work_read=False):
    """Strict per-call settings: no shell, no writes, no URLs, scoped reads and read-only dota MCP."""
    allow = []
    deny = ["command(*)", "write_file(*)", "read_url(*)", "execute_url(*)"]

    allowed = [t for t in tools if t in MATCH_TOOLS]
    if allowed:
        allow += [f"mcp(dota/{name})" for name in allowed]
        deny += [f"mcp(dota/{name})" for name in ALL_DOTA_TOOLS if name not in allowed]
    else:
        deny.append("mcp(*)")

    work_str = str(Path(work).resolve()) if work else ""
    if work and (allow_work_read or allowed):
        if allow_work_read:
            allow.append(f"read_file({work_str})")
        if allowed:
            allow.append(f"read_file({HOME / '.gemini/antigravity-cli/mcp'})")
        for raw in (*DENY_PATHS, str(DATA), *(str(HOME / name) for name in SECRETS)):
            if not _covers(raw, work_str):
                deny.append(f"read_file({raw})")
    else:
        deny.append("read_file(*)")

    return {
        "agentMode": "",
        "toolPermission": "request-review",
        "allowNonWorkspaceAccess": False,
        "disableSlashCommands": True,
        "historySize": 0,
        "sharedServer": "off",
        "permissions": {"allow": allow, "deny": deny},
    }


def ensure_config():
    """Writes MCP config and a restrictive default settings.json inside AGY_HOME."""
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg_dir = HOME / ".gemini" / "config"
    cfg_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    store(
        cfg_dir / "mcp_config.json",
        {"mcpServers": {"dota": {"disabled": False, "serverUrl": f"http://127.0.0.1:{os.getenv('LISTEN_PORT', '8765')}/mcp"}}},
    )
    cli_dir = HOME / ".gemini" / "antigravity-cli"
    cli_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    store(cli_dir / "settings.json", settings_for(work=None, tools=(), allow_work_read=False))


def command(work, tools=(), allow_work_read=False):
    cfg = settings_for(work=work, tools=tools, allow_work_read=allow_work_read)
    return [
        AGY_BIN,
        "--model", MODEL,
        "--no-server",
        "--new-project",
        "--disable-slash-commands",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--log-file", str(Path(work) / "agy.log"),
        "--settings", json.dumps(cfg, separators=(",", ":")),
    ]


def payload(prompt):
    return json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"


def attach(work, images):
    paths = []
    for n, (extension, data) in enumerate(images):
        path = Path(work) / f"screenshot{n}.{extension}"
        path.write_bytes(data)
        paths.append(str(path))
    return paths


def prompt_with_images(prompt, paths):
    if not paths:
        return prompt
    listing = "\n".join(f"{n + 1}. {path}" for n, path in enumerate(paths))
    return (
        "Перед ответом открой и внимательно изучи все приложенные изображения инструментом read_file по порядку:\n"
        + listing
        + "\n\n"
        + prompt
    )


def _rm_path(path):
    try:
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def cleanup(cid="", max_age=600):
    """Deletes per-call conversation files and old transient caches without touching credentials."""
    cli_dir = HOME / ".gemini" / "antigravity-cli"
    sessions_dir = HOME / ".gemini" / "state" / "sessions"
    if cid and CID_RE.fullmatch(cid):
        for folder in (cli_dir / "conversations", cli_dir / "brain", cli_dir / "annotations", sessions_dir):
            if folder.is_dir():
                for entry in folder.glob(cid + "*"):
                    _rm_path(entry)
    cutoff = time.time() - max_age
    for folder in (*(cli_dir / name for name in TRANSIENT_DIRS), sessions_dir):
        if not folder.is_dir():
            continue
        try:
            for entry in folder.iterdir():
                try:
                    if entry.lstat().st_mtime < cutoff:
                        _rm_path(entry)
                except OSError:
                    pass
        except OSError:
            pass


def _parse_stream_lines(lines):
    text = ""
    problem = ""
    cid = ""
    last_step = None
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        kind = ev.get("event")
        if kind == "init":
            cid = str(ev.get("conversation_id") or cid)
        elif kind == "step_update":
            su = ev.get("step_update") or {}
            cid = str(su.get("conversation_id") or cid)
            if su.get("step_type") == "agent_response" and su.get("text_delta"):
                step_idx = su.get("step_index")
                if text and last_step is not None and step_idx != last_step and not text.endswith("\n"):
                    text += "\n\n"
                text += su["text_delta"]
                last_step = step_idx
        elif kind == "result":
            res = ev.get("result") or {}
            cid = str(res.get("conversation_id") or cid)
            status = res.get("status")
            if status != "SUCCESS":
                problem = str(res.get("error") or status or "error")[:200]
            else:
                problem = ""
                if not text.strip() and res.get("response"):
                    text = str(res["response"])
    return text.strip(), problem, cid


def run_text(prompt, tools=(), timeout=480):
    """Runs agy synchronously with no file reads and returns the text response or raises."""
    ensure_config()
    cid = ""
    try:
        with tempfile.TemporaryDirectory(prefix="agy-work-") as work:
            run = subprocess.run(
                command(work, tools=tools, allow_work_read=False),
                input=payload(prompt),
                text=True,
                cwd=work,
                capture_output=True,
                timeout=timeout,
                env=environment(work),
            )
            text, problem, cid = _parse_stream_lines(run.stdout.splitlines())
            if run.returncode or problem or not text:
                raise ValueError(problem or f"agy exited {run.returncode}")
            return text
    finally:
        cleanup(cid)


async def once(prompt, images, timeout=90):
    """One question about pictures: read_file allowed only inside work, no MCP, no memory."""
    ensure_config()
    cid = ""
    try:
        with tempfile.TemporaryDirectory(prefix="agy-work-") as work:
            paths = attach(work, images)
            full_prompt = prompt_with_images(prompt, paths)
            process = await asyncio.create_subprocess_exec(
                *command(work, tools=(), allow_work_read=bool(paths)),
                cwd=work,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=8_000_000,
                env=environment(work),
            )
            try:
                out, _ = await asyncio.wait_for(process.communicate(payload(full_prompt).encode()), timeout)
            except TimeoutError:
                return ""
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            text, problem, cid = _parse_stream_lines(out.decode(errors="replace").splitlines())
            return "" if (process.returncode or problem) else text
    finally:
        cleanup(cid)


async def stream_answer(prompt, work, queue, tools=(), allow_work_read=False, timeout=360):
    """Streams agy NDJSON events into the chat queue and returns (text, problem)."""
    ensure_config()
    text, problem, cid = "", "", ""
    last_step = None
    try:
        process = await asyncio.create_subprocess_exec(
            *command(work, tools=tools, allow_work_read=allow_work_read),
            cwd=work,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8_000_000,
            env=environment(work),
        )
        try:
            process.stdin.write(payload(prompt).encode())
            process.stdin.close()
            async with asyncio.timeout(timeout):
                async for raw in process.stdout:
                    raw_text = raw.decode(errors="replace").strip()
                    if not raw_text:
                        continue
                    try:
                        event = json.loads(raw_text)
                    except ValueError:
                        continue
                    kind = event.get("event")
                    if kind == "init":
                        cid = str(event.get("conversation_id") or cid)
                    elif kind == "step_update":
                        su = event.get("step_update") or {}
                        cid = str(su.get("conversation_id") or cid)
                        step_type = su.get("step_type")
                        if step_type == "agent_response" and su.get("text_delta"):
                            step_idx = su.get("step_index")
                            if text and last_step is not None and step_idx != last_step and not text.endswith("\n"):
                                text += "\n\n"
                                queue.put_nowait({"delta": "\n\n"})
                            delta = su["text_delta"]
                            text += delta
                            queue.put_nowait({"delta": delta})
                            last_step = step_idx
                        elif step_type == "tool" and su.get("state") == "ACTIVE":
                            queue.put_nowait({"tool": su.get("tool_name", "")})
                    elif kind == "result":
                        res = event.get("result") or {}
                        cid = str(res.get("conversation_id") or cid)
                        status = res.get("status")
                        if status != "SUCCESS":
                            problem = str(res.get("error") or status or "error")[:200]
                        else:
                            problem = ""
                            if not text.strip() and res.get("response"):
                                text = str(res["response"])
                                queue.put_nowait({"delta": text})
                await process.wait()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode and not problem:
            problem = f"exit {process.returncode}"
        return text, problem
    finally:
        cleanup(cid)


def signed_in(fresh=False):
    if not enabled():
        return False
    now = time.monotonic()
    if not fresh:
        with _auth_lock:
            # "Not signed in" is rechecked soon: the owner may be signing in right now.
            if now - _auth_cache["at"] < (FRESH_FOR if _auth_cache["ok"] else 10):
                return _auth_cache["ok"]
    try:
        run = subprocess.run(
            [AGY_BIN, "login", "--status"],
            cwd="/tmp",
            env=environment(),
            capture_output=True,
            timeout=10,
        )
        ok = run.returncode == 0
    except Exception:
        ok = False
    with _auth_lock:
        _auth_cache.update(at=time.monotonic(), ok=ok)
    return ok


def _iso_ts(value):
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def map_usage(data):
    """Extracts only safe Gemini quota windows from `agy usage --json`."""
    if not isinstance(data, dict) or data.get("status") != "SUCCESS":
        raise ValueError("Invalid usage payload")
    groups = ((data.get("command") or {}).get("data") or {}).get("groups") or []
    picked = None
    for group in groups:
        if not isinstance(group, dict):
            continue
        name = str(group.get("name") or "").lower()
        buckets = group.get("buckets") or []
        if "gemini" in name or any(isinstance(b, dict) and str(b.get("id") or "").startswith("gemini") for b in buckets):
            picked = group
            break
    if not picked:
        raise ValueError("No Gemini quota group")
    minutes_map = {"5h": 300, "weekly": 10080}
    windows = []
    for b in picked.get("buckets") or []:
        if not isinstance(b, dict) or "remaining_fraction" not in b:
            continue
        minutes = minutes_map.get(str(b.get("window") or ""))
        if not minutes:
            continue
        remaining = max(0, min(100, int(round(float(b["remaining_fraction"]) * 100))))
        windows.append(
            {
                "remaining": remaining,
                "used": 100 - remaining,
                "minutes": minutes,
                "resetsAt": _iso_ts(b.get("reset_time")),
            }
        )
    if not windows:
        raise ValueError("No Gemini quota windows")
    windows.sort(key=lambda w: w["minutes"])
    return {"windows": windows}


def fetch_usage(timeout=15):
    run = subprocess.run(
        [AGY_BIN, "usage", "--json"],
        cwd="/tmp",
        env=environment(),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if run.returncode != 0:
        raise ValueError("agy usage failed")
    return map_usage(json.loads(run.stdout))


def read_usage():
    now = time.monotonic()
    with _usage_lock:
        if _usage_cache["data"] is not None and now - _usage_cache["at"] < FRESH_FOR:
            return _usage_cache["data"]
    data = {**fetch_usage(), "at": int(time.time())}
    with _usage_lock:
        _usage_cache.update(at=time.monotonic(), data=data)
    return data


async def model_route(req):
    if not enabled():
        return Response(status_code=404)
    if req.method == "GET":
        ok = await run_in_threadpool(signed_in)
        return JSONResponse(
            {"provider": provider(), "signed_in": ok, "login_command": LOGIN_COMMAND},
            headers={"Cache-Control": "no-store"},
        )
    if req.headers.get("x-coach") != "1":
        return Response(status_code=403)
    try:
        body = await req.json()
        want = str(body.get("provider", "")).strip()
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"error": "Неверный запрос"}, 400)
    if want not in ("astra", "gemini"):
        return JSONResponse({"error": "Неверная модель"}, 400)
    ok = await run_in_threadpool(signed_in, True)
    if want == "gemini" and not ok:
        return JSONResponse({"error": "Сначала войди в Gemini на сервере"}, 409)
    store(STATE, {"provider": want})
    spent["until"] = 0.0  # the player's own choice beats the stand-in
    return JSONResponse(
        {"provider": want, "signed_in": ok, "login_command": LOGIN_COMMAND},
        headers={"Cache-Control": "no-store"},
    )


async def limits_route(req):
    if not enabled():
        return Response(status_code=404)
    try:
        data = await run_in_threadpool(read_usage)
    except Exception:
        return JSONResponse({"error": "Квоту Gemini сейчас не получить"}, 503, headers={"Cache-Control": "no-store"})
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def install(app):
    if enabled():
        ensure_config()
    app.router.routes.insert(0, Route("/personal/model/limits", limits_route))
    app.router.routes.insert(0, Route("/personal/model", model_route, methods=["GET", "POST"]))
