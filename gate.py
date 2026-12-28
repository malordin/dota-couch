"""Steam OpenID gate and per-user reverse proxy for Dota Coach."""

import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

import httpx
import uvicorn
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse

STEAM_OPENID = "https://steamcommunity.com/openid/login"
OPENID_NS = "http://specs.openid.net/auth/2.0"
OPENID_IDENT = "http://specs.openid.net/auth/2.0/identifier_select"
STEAM_ID_RE = re.compile(r"^https://steamcommunity\.com/openid/id/(\d{17})$")
STEAM_BASE = 76561197960265728
REQUIRED_SIGNED = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"}

SESSION_TTL = 30 * 86400
STATE_TTL = 600
NONCE_TTL = 86400
MAX_BODY = 25_000_000
MAX_GSI_BODY = 200_000
HOP_BY_HOP = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
})
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def page(title, heading, body, status_code=200):
    doc = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;background:#0f1115;color:#eceef3;font:16px/1.55 system-ui,-apple-system,sans-serif}}
main{{width:100%;max-width:400px;padding:28px;border:1px solid #2a2f3a;border-radius:18px;background:#181b22;text-align:center}}
h1{{margin:0 0 12px;font-size:22px}}
p{{margin:0 0 20px;color:#98a0af;font-size:15px}}
code{{display:inline-block;padding:4px 10px;border-radius:8px;background:#0f1115;border:1px solid #2a2f3a;color:#eceef3;font-size:16px}}
a.btn{{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:10px 22px;border-radius:12px;background:linear-gradient(120deg,#4d74f0,#7c5cf0);color:#fff;font-weight:600;text-decoration:none}}
a.btn:hover{{filter:brightness(1.1)}}
</style>
</head>
<body>
<main>
<h1>{html.escape(heading)}</h1>
{body}
</main>
</body>
</html>"""
    headers = {**SECURITY_HEADERS, "Cache-Control": "no-store"}
    return HTMLResponse(doc, status_code=status_code, headers=headers)


def parse_users(raw):
    out = {}
    for item in raw.split():
        if "=" not in item:
            continue
        aid, url = item.split("=", 1)
        aid, url = aid.strip(), url.strip().rstrip("/")
        if aid.isdigit() and int(aid) > 0 and url:
            out[int(aid)] = url
    return out


def parse_ips(raw):
    return {ipaddress.ip_address(x.strip()) for x in raw.split(",") if x.strip()}


def parse_nets(raw):
    return [ipaddress.ip_network(x.strip()) for x in raw.split(",") if x.strip()]


def load_secret(data_dir):
    path = Path(data_dir) / "session-secret"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, secrets.token_hex(32).encode())
            finally:
                os.close(fd)
        except FileExistsError:
            pass
    return path.read_text().strip().encode()


def sign_session(account_id, secret, expiry):
    payload = f"{account_id}.{expiry}"
    sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session(value, secret, now=None):
    parts = value.split(".")
    if len(parts) != 3:
        return None
    aid_s, exp_s, sig = parts
    if not (aid_s.isdigit() and exp_s.isdigit()):
        return None
    expected = hmac.new(secret, f"{aid_s}.{exp_s}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig.encode(), expected.encode()):
        return None
    if int(exp_s) <= (time.time() if now is None else now):
        return None
    return int(aid_s)


def header_items(headers):
    return headers.multi_items() if hasattr(headers, "multi_items") else headers.items()


def hop_headers(headers):
    extra = set()
    for k, val in header_items(headers):
        if k.lower() == "connection":
            for token in val.split(","):
                name = token.strip().lower()
                if name:
                    extra.add(name)
    return HOP_BY_HOP | extra


async def read_body(req, limit):
    cl = req.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > limit:
                return None
        except ValueError:
            return None
    buf = bytearray()
    async for chunk in req.stream():
        buf += chunk
        if len(buf) > limit:
            return None
    return bytes(buf)


def prune(store, ttl, now, cap=10000):
    cutoff = now - ttl
    stale = [k for k, t in store.items() if t < cutoff]
    for k in stale:
        del store[k]
    while len(store) >= cap:
        store.pop(next(iter(store)))


def make_app(
    *,
    public_url=None,
    proxy_ip=None,
    allowed_net=None,
    users=None,
    backend_host=None,
    data_dir=None,
    activity_dir=None,
    backend_transport=None,
    steam_transport=None,
):
    pub = (os.getenv("PUBLIC_URL", "") if public_url is None else public_url).strip().rstrip("/")
    pub_host = urlsplit(pub).netloc.lower()
    proxies = parse_ips(os.getenv("PROXY_IP", "") if proxy_ip is None else proxy_ip)
    nets = parse_nets(os.getenv("ALLOWED_NET", "") if allowed_net is None else allowed_net)
    user_map = parse_users(os.getenv("USERS", "") if users is None else users) if not isinstance(users, dict) else dict(users)
    bhost = (os.getenv("BACKEND_HOST", "") if backend_host is None else backend_host).strip()
    secret = load_secret(os.getenv("GATE_DATA", "/data") if data_dir is None else data_dir)
    act_dir = (os.getenv("ACTIVITY_DIR", "") if activity_dir is None else activity_dir).strip()
    act_path = Path(act_dir) / "activity.json" if act_dir else None
    # Friends the owner let in from the profile: the owner's app writes the list, the gate only reads it.
    friends_path = Path(act_dir) / "friends.json" if act_dir else None
    pending_path = Path(act_dir) / "pending.json" if act_dir else None
    friends_url = os.getenv("FRIENDS_URL", "http://friends-inner").rstrip("/")

    states = {}
    used_nonces = {}
    clients = {"backend": None, "steam": None}
    activity = {}
    last_write = {"at": 0.0}

    def save_activity():
        if act_path is None:
            return
        tmp = act_path.with_name(act_path.name + ".tmp")
        tmp.write_text(json.dumps(activity, ensure_ascii=False))
        os.replace(tmp, act_path)
        last_write["at"] = time.time()

    if act_path is not None:
        try:
            if act_path.exists():
                loaded = json.loads(act_path.read_text())
                if isinstance(loaded, dict):
                    activity.update(loaded)
            else:
                act_path.parent.mkdir(parents=True, exist_ok=True)
                save_activity()
        except Exception as e:
            print("Activity init failed:", type(e).__name__)

    def members():
        """Who may come in right now and where each one's app is: the fixed pair and the friends let in since."""
        try:
            listed = json.loads(friends_path.read_text())
            added = {int(aid): f"{friends_url}:{int(x['port'])}" for aid, x in listed.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            added = {}
        return {**added, **user_map}

    def ask_to_join(account_id):
        """A stranger who proved a Steam account waits in the owner's profile for a yes."""
        if pending_path is None:
            return False
        try:
            try:
                waiting = json.loads(pending_path.read_text())
            except (OSError, ValueError):
                waiting = {}
            waiting[str(account_id)] = int(time.time())
            # Anyone with a Steam account can get here: only the latest ones are kept.
            waiting = dict(sorted(waiting.items(), key=lambda x: x[1])[-20:])
            tmp = pending_path.with_name(pending_path.name + ".tmp")
            tmp.write_text(json.dumps(waiting))
            os.replace(tmp, pending_path)
            return True
        except Exception as e:
            print("Join request failed:", type(e).__name__)
            return False

    def record_activity(account_id, kind=None, *, match=None, hero=None, won=None, name=None, visit=False):
        if act_path is None or not account_id:
            return
        try:
            now = int(time.time())
            aid = str(account_id)
            rec = activity.get(aid)
            if not isinstance(rec, dict):
                rec = {"name": None, "first_seen": now, "last_seen": 0, "events": []}
                activity[aid] = rec
            prev_seen = int(rec.get("last_seen") or 0)
            events = rec.setdefault("events", [])
            dirty = False

            if name and rec.get("name") != name:
                rec["name"] = str(name)[:80]
                dirty = True
            if visit and (not prev_seen or now - prev_seen >= 1800):
                events.append({"t": now, "kind": "visit", "match": None, "hero": None, "won": None})
                dirty = True
            if kind:
                skip = False
                if kind in ("match", "replay") and match is not None:
                    skip = any(e.get("kind") == kind and e.get("match") == match and now - int(e.get("t") or 0) < 1800 for e in reversed(events))
                elif kind == "game":
                    skip = any(e.get("kind") == "game" and now - int(e.get("t") or 0) < 600 for e in reversed(events))
                if not skip:
                    events.append({"t": now, "kind": kind, "match": match, "hero": hero, "won": won})
                    dirty = True

            if len(events) > 200:
                del events[:-200]
            rec["last_seen"] = now
            if dirty or now - last_write["at"] >= 60:
                save_activity()
        except Exception as e:
            print("Activity record failed:", type(e).__name__)

    def match_id_of(req):
        key = req.query_params.get("key", "")
        mid = key.split("-", 1)[0]
        return int(mid) if mid.isdigit() else None

    def is_reset_body(body):
        try:
            return json.loads(body).get("reset") is True
        except Exception:
            return False

    def backend_client():
        if clients["backend"] is None:
            clients["backend"] = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=420.0, write=30.0, pool=10.0),
                follow_redirects=False,
                transport=backend_transport,
            )
        return clients["backend"]

    def steam_client():
        if clients["steam"] is None:
            clients["steam"] = httpx.AsyncClient(
                timeout=httpx.Timeout(12.0),
                follow_redirects=False,
                transport=steam_transport,
            )
        return clients["steam"]

    def client_allowed(ip):
        return ip.is_loopback or ip in proxies or any(ip in net for net in nets)

    def clear_state(res):
        res.delete_cookie("__Host-state", path="/", secure=True, httponly=True, samesite="lax")
        return res

    def auth_failed():
        return clear_state(
            page(
                "Ошибка входа - Dota Coach",
                "Не удалось войти",
                '<p>Steam не подтвердил вход. Попробуй ещё раз.</p><a class="btn" href="/auth/login">Войти через Steam</a>',
                status_code=403,
            )
        )

    return_to = {}  # sign-in state -> the page it was started from
    PAGE = re.compile(r"/\?[A-Za-z0-9=&._-]{1,100}")

    async def auth_login(req):
        if req.method != "GET":
            return PlainTextResponse("Method Not Allowed", 405)
        now = time.time()
        prune(states, STATE_TTL, now, cap=1000)
        state = secrets.token_urlsafe(24)
        states[state] = now
        for old in [s for s in return_to if s not in states]:
            del return_to[old]
        if PAGE.fullmatch(req.query_params.get("next", "")):
            return_to[state] = req.query_params["next"]
        params = {
            "openid.ns": OPENID_NS,
            "openid.mode": "checkid_setup",
            "openid.realm": pub + "/",
            "openid.return_to": f"{pub}/auth/callback?state={state}",
            "openid.claimed_id": OPENID_IDENT,
            "openid.identity": OPENID_IDENT,
        }
        res = RedirectResponse(STEAM_OPENID + "?" + urlencode(params), 303, headers={"Cache-Control": "no-store"})
        res.set_cookie("__Host-state", state, max_age=STATE_TTL, httponly=True, secure=True, samesite="lax", path="/")
        return res

    async def auth_callback(req):
        if req.method != "GET":
            return PlainTextResponse("Method Not Allowed", 405)
        now = time.time()
        q = {}
        for k, v in req.query_params.multi_items():
            if k in q:
                return auth_failed()
            q[k] = v
        state = q.pop("state", "")
        cookie_state = req.cookies.get("__Host-state", "")
        if not (state and cookie_state and hmac.compare_digest(cookie_state.encode(), state.encode())):
            return auth_failed()
        issued = states.pop(state, None)
        if issued is None or now - issued >= STATE_TTL:
            return auth_failed()
        claimed = q.get("openid.claimed_id", "")
        match = STEAM_ID_RE.fullmatch(claimed)
        signed = set(q.get("openid.signed", "").split(","))
        nonce = q.get("openid.response_nonce", "")
        if not (
            q.get("openid.ns") == OPENID_NS
            and q.get("openid.mode") == "id_res"
            and q.get("openid.op_endpoint") == STEAM_OPENID
            and q.get("openid.return_to") == f"{pub}/auth/callback?state={state}"
            and claimed == q.get("openid.identity")
            and match
            and REQUIRED_SIGNED <= signed
            and nonce
        ):
            return auth_failed()
        account_id = int(match.group(1)) - STEAM_BASE
        if account_id <= 0:
            return auth_failed()
        prune(used_nonces, NONCE_TTL, now)
        if nonce in used_nonces:
            return auth_failed()
        # Reserve the nonce before the network round-trip to prevent concurrent replay.
        used_nonces[nonce] = now
        verify_data = {k: v for k, v in q.items() if k.startswith("openid.")}
        verify_data["openid.mode"] = "check_authentication"
        try:
            reply = await steam_client().post(STEAM_OPENID, data=verify_data)
            valid = reply.status_code == 200 and "is_valid:true" in (
                line.strip() for line in reply.text.splitlines()
            )
        except httpx.HTTPError:
            valid = False
        if not valid:
            return auth_failed()
        if account_id not in members():
            asked = ask_to_join(account_id)
            return clear_state(
                page(
                    "Доступ закрыт - Dota Coach",
                    "Заявка отправлена" if asked else "Доступ закрыт",
                    f"<p>Твой Steam Account ID:</p><p><code>{account_id}</code></p>"
                    + ("<p>Владелец сервера увидит заявку у себя в профиле. Когда подтвердит, войди ещё раз.</p>"
                       '<a class="btn" href="/auth/login">Войти ещё раз</a>' if asked
                       else "<p>Отправь это число владельцу сервера, чтобы он добавил тебя.</p>"),
                    status_code=403,
                )
            )
        token = sign_session(account_id, secret, int(now) + SESSION_TTL)
        res = RedirectResponse(return_to.pop(state, "/"), 303, headers={"Cache-Control": "no-store"})
        clear_state(res)
        res.set_cookie("__Host-session", token, max_age=SESSION_TTL, httponly=True, secure=True, samesite="lax", path="/")
        res.set_cookie("gate", "1", max_age=SESSION_TTL, httponly=False, secure=True, samesite="lax", path="/")
        return res

    async def auth_logout(req):
        if req.method != "GET":
            return PlainTextResponse("Method Not Allowed", 405)
        res = RedirectResponse("/", 303, headers={"Cache-Control": "no-store"})
        res.delete_cookie("__Host-session", path="/", secure=True, httponly=True, samesite="lax")
        res.delete_cookie("gate", path="/", secure=True, httponly=False, samesite="lax")
        return res

    trusted = set()  # tokens a backend has accepted

    async def refuse_stranger(req):
        """A screenshot is up to 25 MB and the gate has 192: who sends it is asked before it is read."""
        token = req.headers.get("x-token", "")
        if token in trusted:
            return None
        down = False
        if token and len(token) <= 128 and token.isascii() and req.headers.get("x-coach") == "1":
            headers = {"host": bhost, "x-coach": "1", "x-token": token}
            for backend in set(members().values()):
                try:
                    # An empty log: writes nothing, and only the right backend accepts it.
                    answer = await backend_client().post(backend + "/live/log", content=b"", headers=headers)
                except httpx.HTTPError:
                    down = True
                    continue
                if answer.status_code == 200:
                    trusted.add(token)
                    return None
        return PlainTextResponse("Bad Gateway", 502) if down else PlainTextResponse("Forbidden", 403)

    async def machine_proxy(req, limit):
        body = await read_body(req, limit)
        if body is None:
            return PlainTextResponse("Payload Too Large", 413)
        headers = {"host": bhost, "accept-encoding": "identity"}
        for name in ("content-type", "x-coach", "x-token"):
            if name in req.headers:
                headers[name] = req.headers[name]
        suffix = req.url.path + (f"?{req.url.query}" if req.url.query else "")
        last_403 = None
        had_error = False
        tried = set()
        for aid, backend in members().items():
            if backend in tried:
                continue
            tried.add(backend)
            try:
                upstream = await backend_client().post(backend + suffix, content=body, headers=headers)
            except httpx.HTTPError:
                had_error = True
                continue
            if upstream.status_code == 403:
                last_403 = upstream
                continue
            # A program reporting what it does or looking for a newer one is not its owner playing.
            if 200 <= upstream.status_code < 300 and req.url.path not in ("/live/log", "/live/update", "/live/card"):
                record_activity(aid, "game")
            return copy_response(upstream)
        if had_error:
            return PlainTextResponse("Bad Gateway", 502)
        if last_403 is not None:
            return copy_response(last_403)
        return PlainTextResponse("Forbidden", 403)

    def copy_response(upstream):
        skip = hop_headers(upstream.headers) | {"content-length", "content-encoding", "set-cookie"}
        res = Response(content=upstream.content, status_code=upstream.status_code)
        for k, v in upstream.headers.multi_items():
            if k.lower() not in skip:
                res.headers.append(k, v)
        return res

    async def user_proxy(req, backend, account_id):
        if req.method == "POST" and req.url.path in ("/personal/login", "/personal/logout"):
            return PlainTextResponse("Forbidden", 403)
        if req.method not in ("GET", "HEAD") and req.headers.get("origin") != pub:
            return PlainTextResponse("Forbidden", 403)
        if req.url.path.startswith("/steam/"):  # the owner's LAN profile check, it redirects to a LAN address
            return PlainTextResponse("Not Found", 404)
        body = b"" if req.method in ("GET", "HEAD") else await read_body(req, MAX_BODY)
        if body is None:
            return PlainTextResponse("Payload Too Large", 413)
        skip = hop_headers(req.headers) | {"host", "cookie", "origin", "content-length", "accept-encoding", "forwarded"}
        headers = [("host", bhost), ("accept-encoding", "identity")]
        for k, v in header_items(req.headers):
            kl = k.lower()
            if kl in skip or kl.startswith("x-forwarded-"):
                continue
            headers.append((k, v))
        suffix = req.url.path + (f"?{req.url.query}" if req.url.query else "")
        client = backend_client()
        backend_req = client.build_request(req.method, backend + suffix, headers=headers, content=body)
        # Refuse if httpx normalised or decoded the path differently from what the gate checked.
        if backend_req.url.path != req.url.path:
            return PlainTextResponse("Not Found", 404)

        path = req.url.path
        # The window of the program asks for news every second from the tray: that is not its owner looking.
        if not (req.method == "GET" and path == "/live/chat"):
            record_activity(account_id, visit=True)
        buffered = req.method == "GET" and path in ("/api/report", "/personal/status")
        try:
            upstream = await client.send(backend_req, stream=not buffered)
        except httpx.HTTPError:
            return PlainTextResponse("Bad Gateway", 502)

        if buffered:
            if upstream.status_code == 200:
                try:
                    payload = upstream.json()
                    if path == "/api/report" and isinstance(payload, dict):
                        ps = payload.get("players") or []
                        pi = payload.get("player")
                        hero = ps[pi].get("hero") if isinstance(pi, int) and 0 <= pi < len(ps) else None
                        record_activity(account_id, "match", match=payload.get("id"), hero=hero, won=payload.get("won"))
                    elif path == "/personal/status" and isinstance(payload, dict) and payload.get("name"):
                        record_activity(account_id, name=payload["name"])
                except Exception as e:
                    print("Activity parse failed:", type(e).__name__)
            res = copy_response(upstream)
            res.headers["X-Accel-Buffering"] = "no"
            return res

        if 200 <= upstream.status_code < 300:
            if req.method == "GET" and path == "/api/window":
                record_activity(account_id, "replay", match=match_id_of(req))
            elif req.method == "POST" and path == "/personal/analyze":
                record_activity(account_id, "review", match=match_id_of(req))
            elif req.method == "POST" and path == "/personal/chat" and not is_reset_body(body):
                record_activity(account_id, "chat", match=match_id_of(req))
            elif req.method == "POST" and path == "/live/chat" and not is_reset_body(body):
                record_activity(account_id, "live")

        async def stream():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()

        res_skip = hop_headers(upstream.headers) | {"content-length", "content-encoding", "set-cookie"}
        res = StreamingResponse(stream(), status_code=upstream.status_code)
        for k, v in upstream.headers.multi_items():
            if k.lower() not in res_skip:
                res.headers.append(k, v)
        res.headers["X-Accel-Buffering"] = "no"
        return res

    async def handle(req):
        if not req.client:
            return PlainTextResponse("Forbidden", 403)
        try:
            ip = ipaddress.ip_address(req.client.host)
        except ValueError:
            return PlainTextResponse("Forbidden", 403)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped

        path = req.url.path
        if path == "/health":
            return PlainTextResponse("ok") if ip.is_loopback else PlainTextResponse("Forbidden", 403)

        if not pub_host or not client_allowed(ip) or req.headers.get("host", "").lower() != pub_host:
            return PlainTextResponse("Forbidden", 403)

        if path == "/mcp" or path.startswith("/mcp/"):
            return PlainTextResponse("Not Found", 404)

        if path == "/auth/login":
            return await auth_login(req)
        if path == "/auth/callback":
            return await auth_callback(req)
        if path == "/auth/logout":
            return await auth_logout(req)

        if req.method == "POST" and path == "/gsi":
            return await machine_proxy(req, MAX_GSI_BODY)
        if req.method == "POST" and path == "/live/shot":
            return await refuse_stranger(req) or await machine_proxy(req, MAX_BODY)
        if req.method == "POST" and path in ("/live/log", "/live/update", "/live/card"):
            return await machine_proxy(req, MAX_GSI_BODY)

        account_id = verify_session(req.cookies.get("__Host-session", ""), secret)
        users_now = members()
        if account_id is None or account_id not in users_now:
            if req.method == "GET" and path == "/":
                wanted = "/?" + req.url.query
                login = "/auth/login" + ("?next=" + quote(wanted, safe="") if PAGE.fullmatch(wanted) else "")
                return page(
                    "Вход - Dota Coach",
                    "Dota Coach",
                    f'<p>Личный кабинет тренера по Dota 2.</p><a class="btn" href="{login}">Войти через Steam</a>',
                )
            return PlainTextResponse("Unauthorized", 401, headers={**SECURITY_HEADERS, "Cache-Control": "no-store"})

        return await user_proxy(req, users_now[account_id], account_id)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    for key in ("backend", "steam"):
                        if clients[key] is not None:
                            await clients[key].aclose()
                            clients[key] = None
                    await send({"type": "lifespan.shutdown.complete"})
                    return
            return
        if scope["type"] != "http":
            return
        res = await handle(Request(scope, receive))
        await res(scope, receive, send)

    return app


if __name__ == "__main__":
    uvicorn.run(make_app(), host="0.0.0.0", port=8766, proxy_headers=False, access_log=False)
