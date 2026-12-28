"""Steam OpenID gate, per-user proxy isolation, machine endpoints and server ACL. Run in the app image:

docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/gate.py
"""

import asyncio
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from starlette.applications import Starlette
from starlette.routing import Route

import coach
import friends
import gate
import server

PUBLIC = "https://dota.example.org"
HOST = "dota.example.org"
PROXY_IP = "192.168.0.10"
BACKEND_HOST = "127.0.0.1:8765"
USER1 = 123456789
USER2 = 987654321
STRANGER = 555555555


def steam_id(account_id):
    return f"https://steamcommunity.com/openid/id/{gate.STEAM_BASE + account_id}"


class ChunkStream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


def make_client(app, client_ip=PROXY_IP):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(client_ip, 40000)),
        base_url=PUBLIC,
        follow_redirects=False,
    )


async def raw_request(app, method, path, headers=None, client_ip=PROXY_IP):
    """Calls the ASGI app directly without httpx URL normalisation."""
    raw_headers = [(b"host", HOST.encode())]
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode(), v.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": raw_headers,
        "client": (client_ip, 40000),
        "server": (HOST, 443),
    }
    sent_body = False
    done = asyncio.Event()

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await done.wait()
        return {"type": "http.disconnect"}

    status = 0
    chunks = []

    async def send(msg):
        nonlocal status
        if msg["type"] == "http.response.start":
            status = msg["status"]
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))
            if not msg.get("more_body", False):
                done.set()

    await app(scope, receive, send)
    return status, b"".join(chunks)


async def login_flow(client, account_id, nonce, overrides=None, cookie_override=None):
    r = await client.get("/auth/login")
    assert r.status_code == 303, r.status_code
    loc = r.headers["location"]
    assert loc.startswith(gate.STEAM_OPENID + "?"), loc
    parsed = parse_qs(urlsplit(loc).query)
    return_to = parsed["openid.return_to"][0]
    state = parse_qs(urlsplit(return_to).query)["state"][0]
    state_cookie = r.cookies.get("__Host-state")
    assert state_cookie == state
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "secure" in r.headers["set-cookie"].lower()

    params = {
        "state": state,
        "openid.ns": gate.OPENID_NS,
        "openid.mode": "id_res",
        "openid.op_endpoint": gate.STEAM_OPENID,
        "openid.claimed_id": steam_id(account_id),
        "openid.identity": steam_id(account_id),
        "openid.return_to": return_to,
        "openid.response_nonce": nonce,
        "openid.assoc_handle": "12345",
        "openid.signed": "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
        "openid.sig": "mock-sig",
    }
    if overrides:
        for k, v in overrides.items():
            if v is None:
                params.pop(k, None)
            else:
                params[k] = v
    cookies = {"__Host-state": state_cookie if cookie_override is None else cookie_override}
    return await client.get("/auth/callback?" + urlencode(params), cookies=cookies), params, cookies


async def main():
    calls = []
    down = {"u2": False}
    steam_valid = {"ok": True}

    def steam_handler(request):
        assert str(request.url) == gate.STEAM_OPENID, request.url
        assert request.method == "POST"
        body = parse_qs(request.content.decode())
        assert body.get("openid.mode") == ["check_authentication"], body
        text = "ns:http://specs.openid.net/auth/2.0\nis_valid:" + ("true\n" if steam_valid["ok"] else "false\n")
        return httpx.Response(200, text=text)

    def backend_handler(request):
        which = request.url.host
        if which == "u2" and down["u2"]:
            raise httpx.ConnectError("backend down")
        calls.append((which, request.method, request.url.path, request.url.query.decode(), dict(request.headers), request.content))
        if request.url.path == "/gsi":
            tok = json.loads(request.content).get("auth", {}).get("token")
            if (which == "u1" and tok == "tok-u1") or (which == "u2" and tok == "tok-u2"):
                return httpx.Response(200, text=f"gsi:{which}")
            return httpx.Response(403)
        if request.url.path in ("/live/shot", "/live/log", "/live/update"):
            tok = request.headers.get("x-token")
            if request.headers.get("x-coach") == "1" and (
                (which == "u1" and tok == "tok-u1") or (which == "u2" and tok == "tok-u2")
            ):
                return httpx.Response(200, json={"who": which, "path": request.url.path})
            return httpx.Response(403)
        if request.url.path == "/stream":
            return httpx.Response(
                200,
                headers={"content-type": "application/x-ndjson"},
                stream=ChunkStream([b'{"delta":"a"}\n', b'{"delta":"b"}\n']),
            )
        return httpx.Response(200, json={"backend": which, "path": request.url.path, "query": request.url.query.decode()})

    with tempfile.TemporaryDirectory() as tmp:
        users_env = f"{USER1}=http://u1:8765 =http://ignored:8765 {USER2}=http://u2:8765"
        assert gate.parse_users(users_env) == {USER1: "http://u1:8765", USER2: "http://u2:8765"}

        app = gate.make_app(
            public_url=PUBLIC,
            proxy_ip=PROXY_IP,
            allowed_net="192.168.0.0/24",
            users=users_env,
            backend_host=BACKEND_HOST,
            data_dir=tmp,
            backend_transport=httpx.MockTransport(backend_handler),
            steam_transport=httpx.MockTransport(steam_handler),
        )
        secret_path = Path(tmp) / "session-secret"
        assert secret_path.exists()
        assert stat.S_IMODE(secret_path.stat().st_mode) == 0o600, "secret must be 0600"
        secret = secret_path.read_text().strip().encode()

        # 1. Host, client IP, and /health access controls.
        async with make_client(app, "127.0.0.1") as local_c:
            r = await local_c.get("/health", headers={"host": "127.0.0.1:8766"})
            assert r.status_code == 200 and r.text == "ok"
        async with make_client(app, PROXY_IP) as proxy_c:
            assert (await proxy_c.get("/health")).status_code == 403, "/health is loopback only"
            assert (await proxy_c.get("/", headers={"host": "evil.example.org"})).status_code == 403, "wrong host refused"
        async with make_client(app, "8.8.8.8") as foreign_c:
            assert (await foreign_c.get("/")).status_code == 403, "foreign client refused"
            assert (await foreign_c.get("/health")).status_code == 403

        # 2. No session: GET / gives login page; everything else gives 401; /mcp gives 404.
        async with make_client(app, PROXY_IP) as c:
            r = await c.get("/")
            assert r.status_code == 200
            assert "Войти через Steam" in r.text and "/auth/login" in r.text
            assert "http://" not in r.text and "https://" not in r.text, "no external assets on login page"
            assert (await c.get("/api/library")).status_code == 401
            assert (await c.post("/")).status_code == 401
            assert (await c.get("/mcp")).status_code == 404
            assert (await c.get("/mcp/tools")).status_code == 404
            # A sign-in started from the window over the game comes back to it, and only to own pages.
            r = await c.get("/?overlay")
            assert 'href="/auth/login?next=%2F%3Foverlay"' in r.text
            r = await c.get("/?x=//evil.example")
            assert 'href="/auth/login"' in r.text

            assert not calls, "no backend called without session"

            # 3. Bad and replayed OpenID answers are refused.
            r, _, _ = await login_flow(c, USER1, "n-bad-mode", {"openid.mode": "cancel"})
            assert r.status_code == 403 and "__Host-session" not in r.cookies
            r, _, _ = await login_flow(c, USER1, "n-bad-ep", {"openid.op_endpoint": "https://evil.example/openid"})
            assert r.status_code == 403
            r, _, _ = await login_flow(c, USER1, "n-bad-ret", {"openid.return_to": "https://evil.example/cb"})
            assert r.status_code == 403
            r, _, _ = await login_flow(c, USER1, "n-bad-id", {"openid.identity": steam_id(USER2)})
            assert r.status_code == 403
            r, _, _ = await login_flow(c, USER1, "n-bad-re", {"openid.claimed_id": "https://steamcommunity.com/openid/id/123", "openid.identity": "https://steamcommunity.com/openid/id/123"})
            assert r.status_code == 403
            r, _, _ = await login_flow(c, USER1, "n-bad-sig", {"openid.signed": "op_endpoint,claimed_id,identity,return_to"})
            assert r.status_code == 403
            r, _, _ = await login_flow(c, USER1, "n-bad-cookie", cookie_override="wrong-state")
            assert r.status_code == 403
            steam_valid["ok"] = False
            r, _, _ = await login_flow(c, USER1, "n-steam-false")
            assert r.status_code == 403
            steam_valid["ok"] = True

            # Stranger gets 403 Russian page with their account id and no session.
            r, _, _ = await login_flow(c, STRANGER, "n-stranger")
            assert r.status_code == 403 and str(STRANGER) in r.text and "__Host-session" not in r.cookies

            # 4. Valid login for USER1 + replay refusal (both exact replay and same nonce with fresh state).
            r, cb_params, cb_cookies = await login_flow(c, USER1, "n-user1-ok")
            assert r.status_code == 303 and r.headers["location"] == "/"
            cookie1 = r.cookies.get("__Host-session")
            assert cookie1 and r.cookies.get("gate") == "1"
            set_cookies = r.headers.get_list("set-cookie")
            sess_hdr = next(h for h in set_cookies if h.startswith("__Host-session=")).lower()
            gate_hdr = next(h for h in set_cookies if h.startswith("gate=")).lower()
            assert "httponly" in sess_hdr and "secure" in sess_hdr and "samesite=lax" in sess_hdr and "path=/" in sess_hdr
            assert "httponly" not in gate_hdr and "secure" in gate_hdr

            r_replay1 = await c.get("/auth/callback?" + urlencode(cb_params), cookies=cb_cookies)
            assert r_replay1.status_code == 403, "exact callback replay must be refused"
            r_replay2, _, _ = await login_flow(c, USER1, "n-user1-ok")
            assert r_replay2.status_code == 403, "replayed nonce with fresh state must be refused"

            # Valid login for USER2.
            r2, _, _ = await login_flow(c, USER2, "n-user2-ok")
            assert r2.status_code == 303
            cookie2 = r2.cookies.get("__Host-session")
            assert cookie2

            # 5. Forged, expired, and foreign-account cookies are refused.
            forged = cookie1[:-2] + ("00" if not cookie1.endswith("00") else "11")
            expired = gate.sign_session(USER1, secret, int(time.time()) - 10)
            foreign = gate.sign_session(STRANGER, secret, int(time.time()) + 3600)
            for bad_cookie in (forged, expired, foreign, "garbage"):
                r = await c.get("/api/library", cookies={"__Host-session": bad_cookie})
                assert r.status_code == 401, f"bad cookie accepted: {bad_cookie}"
                r = await c.get("/", cookies={"__Host-session": bad_cookie})
                assert r.status_code == 200 and "Войти через Steam" in r.text
            assert not calls, "no backend called for bad cookies"

            # 6. Per-user backend routing, header stripping, streaming, Origin check, /mcp 404, 502.
            r = await c.get(
                "/api/report?key=1-0",
                cookies={"__Host-session": cookie1, "other": "secret"},
                headers={"X-Forwarded-For": "1.2.3.4", "X-Forwarded-Proto": "https", "Connection": "X-Custom", "X-Custom": "drop"},
            )
            assert r.status_code == 200 and r.json() == {"backend": "u1", "path": "/api/report", "query": "key=1-0"}
            assert r.headers.get("x-accel-buffering") == "no"
            _, _, _, _, sent_headers, _ = calls[-1]
            assert sent_headers["host"] == BACKEND_HOST
            assert "cookie" not in sent_headers and "origin" not in sent_headers
            assert "x-forwarded-for" not in sent_headers and "x-forwarded-proto" not in sent_headers
            assert "x-custom" not in sent_headers

            r = await c.get("/api/library", cookies={"__Host-session": cookie2})
            assert r.status_code == 200 and r.json()["backend"] == "u2"

            # Streaming NDJSON.
            r = await c.get("/stream", cookies={"__Host-session": cookie1})
            assert r.status_code == 200 and r.text == '{"delta":"a"}\n{"delta":"b"}\n'
            assert r.headers.get("x-accel-buffering") == "no"

            # /mcp is still 404 even with a valid session, including traversal and double-encoded paths.
            before_calls = len(calls)
            assert (await c.get("/mcp", cookies={"__Host-session": cookie1})).status_code == 404
            assert (await c.post("/mcp/rpc", cookies={"__Host-session": cookie1}, headers={"Origin": PUBLIC})).status_code == 404
            for sneaky in ("/x/../mcp", "/./mcp", "/%6Dcp"):
                st, _ = await raw_request(app, "GET", sneaky, {"Cookie": f"__Host-session={cookie1}"})
                assert st == 404, f"bypass via {sneaky}: got {st}"
            st, _ = await raw_request(app, "POST", "/x/../personal/login", {"Cookie": f"__Host-session={cookie1}", "Origin": PUBLIC})
            assert st == 404, f"traversal to login must be 404, got {st}"
            assert len(calls) == before_calls
            # Confirm raw_request reaches the backend for a normal path.
            st, _ = await raw_request(app, "GET", "/api/library", {"Cookie": f"__Host-session={cookie1}"})
            assert st == 200 and len(calls) == before_calls + 1

            # Shared Codex login/logout is blocked from the gate for every signed-in user.
            before_calls = len(calls)
            for ck in (cookie1, cookie2):
                for ep in ("/personal/login", "/personal/logout"):
                    r = await c.post(ep, cookies={"__Host-session": ck}, headers={"Origin": PUBLIC, "X-Coach": "1"})
                    assert r.status_code == 403, f"{ep} must be 403 via gate, got {r.status_code}"
            assert len(calls) == before_calls

            # Non-GET/HEAD requires Origin == PUBLIC_URL.
            assert (await c.post("/personal/sync", cookies={"__Host-session": cookie1})).status_code == 403
            assert (await c.post("/personal/sync", cookies={"__Host-session": cookie1}, headers={"Origin": "https://evil.example"})).status_code == 403
            r = await c.post("/personal/sync", cookies={"__Host-session": cookie1}, headers={"Origin": PUBLIC, "X-Coach": "1"}, content=b"{}")
            assert r.status_code == 200 and r.json()["backend"] == "u1"
            assert "origin" not in calls[-1][4], "Origin must not be forwarded to backend"

            # Backend down gives 502.
            down["u2"] = True
            assert (await c.get("/api/library", cookies={"__Host-session": cookie2})).status_code == 502
            down["u2"] = False

            # Logout clears cookies.
            r = await c.get("/auth/logout", cookies={"__Host-session": cookie1, "gate": "1"})
            assert r.status_code == 303 and r.headers["location"] == "/"
            logout_hdrs = " ".join(r.headers.get_list("set-cookie")).lower()
            assert "__host-session=" in logout_hdrs and "max-age=0" in logout_hdrs and "gate=" in logout_hdrs

            # 7. Machine endpoints (/gsi and /live/shot) need no session or Origin and route by token.
            r = await c.post("/gsi", headers={"Content-Type": "application/json"}, content=json.dumps({"auth": {"token": "tok-u2"}}).encode())
            assert r.status_code == 200 and r.text == "gsi:u2"
            r = await c.post("/gsi", headers={"Content-Type": "application/json"}, content=json.dumps({"auth": {"token": "wrong"}}).encode())
            assert r.status_code == 403
            r = await c.post("/gsi", headers={"Content-Type": "application/json"}, content=b"x" * (gate.MAX_GSI_BODY + 1))
            assert r.status_code == 413

            r = await c.post("/live/shot", headers={"Content-Type": "image/png", "x-coach": "1", "x-token": "tok-u2"}, content=b"img")
            assert r.status_code == 200 and r.json()["who"] == "u2"
            calls.clear()
            r = await c.post("/live/shot", headers={"Content-Type": "image/png", "x-coach": "1", "x-token": "wrong"}, content=b"img")
            assert r.status_code == 403
            assert not any(x[2] == "/live/shot" or x[5] for x in calls), "a stranger's picture is not even read"
            r = await c.post("/live/log", headers={"x-coach": "1", "x-token": "tok-u2"}, content=b"line")
            assert r.status_code == 200 and r.json()["path"] == "/live/log", "the program's log needs no session"
            r = await c.post("/live/update", headers={"x-coach": "1", "x-token": "tok-u2"}, content=b"build")
            assert r.status_code == 200 and r.json()["path"] == "/live/update", "neither does its update"

    # 8. server.py ALLOWED_NET list and DENY_IP check.
    orig_allowed, orig_denied = server.allowed, server.denied
    try:
        server.allowed = server.parse_networks("192.168.0.0/24, 10.231.57.2/32")
        server.denied = server.parse_denied("192.168.0.10")
        assert server.local("192.168.0.5"), "LAN client admitted"
        assert server.local("10.231.57.2"), "gate IP in second network admitted"
        assert not server.local("10.231.57.3"), "guest container refused"
        assert not server.local("192.168.0.10"), "DENY_IP refused even inside ALLOWED_NET"
        assert server.local("127.0.0.1"), "loopback admitted"
        assert server.local("::ffff:10.231.57.2"), "IPv4-mapped IPv6 handled"
        assert not server.local("::ffff:192.168.0.10"), "IPv4-mapped DENY_IP refused"
    finally:
        server.allowed, server.denied = orig_allowed, orig_denied

    # 9. coach.py reports verified=True when PUBLIC_URL is set.
    dash_app = Starlette(routes=[Route("/personal/{op}", coach.dashboard, methods=["GET", "POST"])])
    (coach.DATA / "verified.json").unlink(missing_ok=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=dash_app), base_url="http://test") as dc:
        os.environ.pop("PUBLIC_URL", None)
        assert (await dc.get("/personal/status")).json()["verified"] is False
        os.environ["PUBLIC_URL"] = PUBLIC
        assert (await dc.get("/personal/status")).json()["verified"] is True
        os.environ.pop("PUBLIC_URL", None)

    # 10. Activity tracking in gate.py and /personal/activity in coach.py.
    def act_backend(request):
        which = request.url.host
        p = request.url.path
        if p == "/personal/status":
            return httpx.Response(200, json={"name": "OwnerNick" if which == "u1" else "FriendNick"})
        if p == "/api/report":
            return httpx.Response(
                200,
                json={"id": 910000001, "player": 0, "won": False, "players": [{"hero": "Slark"}]},
            )
        if p == "/api/window":
            return httpx.Response(200, json={"frames": []})
        if p == "/personal/analyze":
            return httpx.Response(200, json={"ai": {"state": "queued"}})
        if p in ("/personal/chat", "/live/chat"):
            return httpx.Response(
                200,
                headers={"content-type": "application/x-ndjson"},
                stream=ChunkStream([b'{"delta":"ok"}\n']),
            )
        if p == "/gsi":
            tok = json.loads(request.content).get("auth", {}).get("token")
            return httpx.Response(200, text="ok") if (which == "u2" and tok == "tok-u2") else httpx.Response(403)
        if p == "/live/shot":
            tok = request.headers.get("x-token")
            return httpx.Response(200, json={}) if (which == "u2" and tok == "tok-u2") else httpx.Response(403)
        return httpx.Response(200, json={})

    with tempfile.TemporaryDirectory() as tmp:
        act_dir = str(Path(tmp) / "act")
        users_env = f"{USER1}=http://u1:8765 {USER2}=http://u2:8765"
        act_app = gate.make_app(
            public_url=PUBLIC,
            proxy_ip=PROXY_IP,
            allowed_net="192.168.0.0/24",
            users=users_env,
            backend_host=BACKEND_HOST,
            data_dir=tmp,
            activity_dir=act_dir,
            backend_transport=httpx.MockTransport(act_backend),
            steam_transport=httpx.MockTransport(steam_handler),
        )
        secret = (Path(tmp) / "session-secret").read_text().strip().encode()
        ck1 = gate.sign_session(USER1, secret, int(time.time()) + 3600)
        ck2 = gate.sign_session(USER2, secret, int(time.time()) + 3600)

        async with make_client(act_app, PROXY_IP) as c:
            # Owner activity (must be filtered out by coach /personal/activity).
            assert (await c.get("/personal/status", cookies={"__Host-session": ck1})).status_code == 200
            assert (await c.get("/api/report?key=910000001-0", cookies={"__Host-session": ck1})).status_code == 200

            # Friend activity across all tracked kinds + dedupe + reset ignored + streaming preserved.
            assert (await c.get("/personal/status", cookies={"__Host-session": ck2})).status_code == 200
            assert (await c.get("/api/report?key=910000001-0", cookies={"__Host-session": ck2})).status_code == 200
            assert (await c.get("/api/report?key=910000001-0", cookies={"__Host-session": ck2})).status_code == 200
            assert (await c.get("/api/window?key=910000001-0&at=100", cookies={"__Host-session": ck2})).status_code == 200
            assert (await c.get("/api/window?key=910000001-0&at=120", cookies={"__Host-session": ck2})).status_code == 200
            assert (
                await c.post("/personal/analyze?key=910000001-0", cookies={"__Host-session": ck2}, headers={"Origin": PUBLIC, "X-Coach": "1"})
            ).status_code == 200
            rc = await c.post(
                "/personal/chat?key=910000001-0",
                cookies={"__Host-session": ck2},
                headers={"Origin": PUBLIC, "X-Coach": "1"},
                content=json.dumps({"message": "secret chat text"}).encode(),
            )
            assert rc.status_code == 200 and rc.text == '{"delta":"ok"}\n'
            assert (
                await c.post(
                    "/personal/chat?key=910000001-0",
                    cookies={"__Host-session": ck2},
                    headers={"Origin": PUBLIC, "X-Coach": "1"},
                    content=json.dumps({"reset": True}).encode(),
                )
            ).status_code == 200
            rl = await c.post(
                "/live/chat",
                cookies={"__Host-session": ck2},
                headers={"Origin": PUBLIC, "X-Coach": "1"},
                content=json.dumps({"message": "secret live text"}).encode(),
            )
            assert rl.status_code == 200 and rl.text == '{"delta":"ok"}\n'
            assert (
                await c.post("/gsi", headers={"Content-Type": "application/json"}, content=json.dumps({"auth": {"token": "tok-u2"}}).encode())
            ).status_code == 200
            assert (
                await c.post("/live/shot", headers={"Content-Type": "image/png", "x-coach": "1", "x-token": "tok-u2"}, content=b"img")
            ).status_code == 200

        raw_act = (Path(act_dir) / "activity.json").read_text()
        assert "secret chat text" not in raw_act and "secret live text" not in raw_act
        assert "tok-u2" not in raw_act and PROXY_IP not in raw_act

        # Check coach /personal/activity filters out owner and returns friend newest first.
        act_coach = Starlette(routes=[])
        act_coach.router.routes.insert(0, Route("/personal/{op}", coach.dashboard, methods=["GET", "POST"]))
        act_coach.router.routes.insert(0, Route("/personal/activity", coach.activity_route))
        orig_acc, orig_act_dir = coach.ACCOUNT, os.environ.get("ACTIVITY_DIR")
        try:
            coach.ACCOUNT = USER1
            os.environ["ACTIVITY_DIR"] = act_dir
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=act_coach), base_url="http://test") as ac:
                r = await ac.get("/personal/activity")
                assert r.status_code == 200, (r.status_code, r.text)
                accs = r.json()["accounts"]
                assert len(accs) == 1 and accs[0]["account"] == USER2, accs
                assert accs[0]["name"] == "FriendNick"
                kinds = [e["kind"] for e in accs[0]["events"]]
                # Stored newest first; match, replay, game each deduped once, reset ignored.
                assert kinds == ["game", "live", "chat", "review", "replay", "match", "visit"], kinds
                match_ev = next(e for e in accs[0]["events"] if e["kind"] == "match")
                assert match_ev["match"] == 910000001 and match_ev["hero"] == "Slark" and match_ev["won"] is False

                os.environ.pop("ACTIVITY_DIR", None)
                assert (await ac.get("/personal/activity")).status_code == 404
        finally:
            coach.ACCOUNT = orig_acc
            if orig_act_dir is None:
                os.environ.pop("ACTIVITY_DIR", None)
            else:
                os.environ["ACTIVITY_DIR"] = orig_act_dir

        # Recording failure (unwritable path: regular file used as directory) must not break proxying.
        blocker = Path(tmp) / "not-a-dir"
        blocker.write_text("x")
        broken_app = gate.make_app(
            public_url=PUBLIC,
            proxy_ip=PROXY_IP,
            allowed_net="192.168.0.0/24",
            users=users_env,
            backend_host=BACKEND_HOST,
            data_dir=tmp,
            activity_dir=str(blocker),
            backend_transport=httpx.MockTransport(act_backend),
            steam_transport=httpx.MockTransport(steam_handler),
        )
        async with make_client(broken_app, PROXY_IP) as c:
            assert (await c.get("/api/report?key=910000001-0", cookies={"__Host-session": ck2})).status_code == 200
            r_stream = await c.post(
                "/personal/chat?key=910000001-0",
                cookies={"__Host-session": ck2},
                headers={"Origin": PUBLIC, "X-Coach": "1"},
                content=json.dumps({"message": "hi"}).encode(),
            )
            assert r_stream.status_code == 200 and r_stream.text == '{"delta":"ok"}\n'
            assert (
                await c.post("/gsi", headers={"Content-Type": "application/json"}, content=json.dumps({"auth": {"token": "tok-u2"}}).encode())
            ).status_code == 200

    # A stranger asks to join, the owner says yes in the profile, the same account gets in; a no takes it away.
    with tempfile.TemporaryDirectory() as tmp:
        shared = Path(tmp) / "shared"
        join_app = gate.make_app(
            public_url=PUBLIC, proxy_ip=PROXY_IP, allowed_net="192.168.0.0/24",
            users=f"{USER1}=http://u1:8765", backend_host=BACKEND_HOST, data_dir=tmp, activity_dir=str(shared),
            backend_transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"backend": f"{request.url.host}:{request.url.port}"})),
            steam_transport=httpx.MockTransport(steam_handler),
        )
        os.environ["ACTIVITY_DIR"] = str(shared)
        coach.steam_name = lambda account: "кореш"
        owner = Starlette(routes=[Route("/personal/friends", coach.friends_route, methods=["GET", "POST"])])
        try:
            async with make_client(join_app, PROXY_IP) as c, httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=owner), base_url="http://coach") as boss:
                r, _, _ = await login_flow(c, STRANGER, "n-ask")
                assert r.status_code == 403 and "Заявка отправлена" in r.text
                seen = (await boss.get("/personal/friends")).json()
                assert [x["account"] for x in seen["pending"]] == [STRANGER] and not seen["friends"]
                assert (await boss.post("/personal/friends", json={"account": STRANGER, "approve": True})).status_code == 403
                for wrong in ({"account": "1/../x", "approve": True}, {"account": STRANGER, "approve": "no"}):
                    r = await boss.post("/personal/friends", json=wrong, headers={"X-Coach": "1"})
                    assert r.status_code == 400, wrong
                r = await boss.post("/personal/friends", json={"account": STRANGER, "approve": True}, headers={"X-Coach": "1"})
                assert r.json()["pending"] == [] and r.json()["friends"] == [{"account": STRANGER, "name": "кореш"}]
                assert json.loads((shared / "friends.json").read_text()) == {str(STRANGER): {"port": 8801}}

                r, _, _ = await login_flow(c, STRANGER, "n-let-in")
                assert r.status_code == 303
                cookie = r.cookies.get("__Host-session")
                r = await c.get("/api/library", cookies={"__Host-session": cookie})
                assert r.json()["backend"] == "friends-inner:8801", "a friend has an app of their own"
                await boss.post("/personal/friends", json={"account": STRANGER, "approve": False}, headers={"X-Coach": "1"})
                r = await c.get("/api/library", cookies={"__Host-session": cookie})
                assert r.status_code == 401, "access taken away at once"
        finally:
            os.environ.pop("ACTIVITY_DIR", None)

    # The service follows the list: starts who is new, stops who is gone.
    stopped, started = [], []

    class Process:
        def __init__(self, account):
            self.account = account

        def poll(self):
            return None

        def terminate(self):
            stopped.append(self.account)

        def wait(self, timeout):
            pass

    friends.start = lambda account, port: started.append((account, port)) or Process(account)
    running = {}
    friends.follow(running, {5: 8801})
    friends.follow(running, {5: 8801})
    friends.follow(running, {6: 8802})
    assert started == [(5, 8801), (6, 8802)] and stopped == [5] and list(running) == [6]


asyncio.run(main())
print("OK: gate")
