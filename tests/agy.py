"""Tests for Antigravity CLI (agy) model switcher, strict permissions, streaming, quota and cleanup.

Run in the app image:
docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v ./tests:/app/tests:ro <image> python -B tests/agy.py
"""

import asyncio
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from starlette.applications import Starlette
from starlette.routing import Route

import agy
import chat
import coach
import dota

SAMPLE_USAGE = {
    "conversation_id": "",
    "status": "SUCCESS",
    "response": "Gemini Models\tWeekly Limit Remaining\t80%\t2026-12-29T07:03:01Z\n",
    "duration_seconds": 0,
    "num_turns": 0,
    "usage": {"input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 0},
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "window": "weekly",
                            "remaining_fraction": 0.8029,
                            "reset_time": "2026-12-29T07:03:01Z",
                        },
                        {
                            "id": "gemini-5h",
                            "window": "5h",
                            "remaining_fraction": 0.9686,
                            "reset_time": "2026-12-25T22:29:56Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [
                        {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 1},
                    ],
                },
            ]
        },
    },
}


def make_fake_agy(bin_dir: Path, log_file: Path, state_file: Path) -> Path:
    script = bin_dir / "agy"
    code = f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

log_file = Path({str(log_file)!r})
state_file = Path({str(state_file)!r})
state = json.loads(state_file.read_text()) if state_file.exists() else {{}}
args = sys.argv[1:]

if args[:2] == ["login", "--status"]:
    sys.exit(0 if state.get("signed_in") else 1)

if args[:2] == ["usage", "--json"]:
    count = state.get("usage_calls", 0) + 1
    state["usage_calls"] = count
    state_file.write_text(json.dumps(state))
    if state.get("usage_fail"):
        sys.exit(1)
    print(json.dumps({SAMPLE_USAGE!r}), flush=True)
    sys.exit(0)

stdin_data = sys.stdin.read()
rec = {{
    "argv": args,
    "cwd": os.getcwd(),
    "env": {{
        "HOME": os.environ.get("HOME"),
        "TMPDIR": os.environ.get("TMPDIR"),
        "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME"),
        "AGY_CLI_DISABLE_AUTO_UPDATE": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE"),
        "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": os.environ.get("AGY_CLI_FORCE_FILE_TOKEN_STORAGE"),
    }},
    "stdin": stdin_data,
    "files": sorted(p.name for p in Path(os.getcwd()).iterdir()),
}}
with log_file.open("a") as f:
    f.write(json.dumps(rec) + "\\n")

cid = "conv-test-12345678"
home = Path(os.environ["HOME"])
for sub in (".gemini/antigravity-cli/conversations", ".gemini/antigravity-cli/brain", ".gemini/antigravity-cli/annotations", ".gemini/state/sessions"):
    d = home / sub
    d.mkdir(parents=True, exist_ok=True)
    if sub.endswith("brain"):
        (d / cid).mkdir(exist_ok=True)
        (d / cid / "artifact.md").write_text("temp")
    else:
        (d / (cid + ".pb")).write_text("temp")

if state.get("fail_mode") == "exit":
    sys.exit(1)
if state.get("fail_mode") == "error_event":
    print(json.dumps({{"event": "init", "conversation_id": cid, "init": {{"cwd": os.getcwd()}}}}), flush=True)
    print(json.dumps({{"event": "result", "result": {{"conversation_id": cid, "status": "ERROR", "error": "quota exceeded", "response": ""}}}}), flush=True)
    sys.exit(0)

reply = state.get("reply", "Ответ от Gemini " + "x" * 60)
print(json.dumps({{"event": "init", "conversation_id": cid, "init": {{"cwd": os.getcwd()}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"conversation_id": cid, "step_index": 1, "state": "ACTIVE", "step_type": "tool", "tool_name": "hero_info"}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"conversation_id": cid, "step_index": 2, "state": "ACTIVE", "step_type": "agent_response", "text_delta": reply[:12]}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"conversation_id": cid, "step_index": 2, "state": "DONE", "step_type": "agent_response", "text_delta": reply[12:]}}}}), flush=True)
print(json.dumps({{"event": "result", "result": {{"conversation_id": cid, "status": "SUCCESS", "response": reply}}}}), flush=True)
"""
    script.write_text(code)
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def parse_settings(rec):
    argv = rec["argv"]
    assert "--model" in argv and argv[argv.index("--model") + 1] == "gemini-4-neon-medium", argv
    assert "--no-server" in argv and "--new-project" in argv and "--disable-slash-commands" in argv, argv
    assert "--input-format" in argv and argv[argv.index("--input-format") + 1] == "stream-json", argv
    assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "stream-json", argv
    for forbidden in ("--conversation", "--continue", "-c", "-r", "--resume", "--dangerously-skip-permissions"):
        assert forbidden not in argv, (forbidden, argv)
    log_path = argv[argv.index("--log-file") + 1]
    assert Path(log_path).parent == Path(rec["cwd"]), (log_path, rec["cwd"])
    assert rec["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"] == "1", rec["env"]
    assert rec["env"]["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] == "1", rec["env"]
    assert rec["env"]["TMPDIR"] == rec["cwd"], rec["env"]
    assert rec["env"]["XDG_CACHE_HOME"].startswith(rec["cwd"]), rec["env"]
    cfg = json.loads(argv[argv.index("--settings") + 1])
    assert cfg["agentMode"] == ""
    assert cfg["toolPermission"] == "request-review"
    assert cfg["allowNonWorkspaceAccess"] is False
    assert cfg["disableSlashCommands"] is True
    assert cfg["historySize"] == 0
    assert cfg["sharedServer"] == "off"
    deny = set(cfg["permissions"]["deny"])
    for rule in ("command(*)", "write_file(*)", "read_url(*)", "execute_url(*)"):
        assert rule in deny, (rule, deny)
    return cfg


async def main():
    # Pure usage mapping check: only safe fields, sorted 5h then weekly.
    mapped = agy.map_usage(SAMPLE_USAGE)
    assert mapped == {
        "windows": [
            {"remaining": 97, "used": 3, "minutes": 300, "resetsAt": 1798237796},
            {"remaining": 80, "used": 20, "minutes": 10080, "resetsAt": 1798527781},
        ]
    }, mapped

    orig_env_agy = os.environ.get("AGY")
    orig_path = os.environ.get("PATH", "")
    orig_home = agy.HOME
    orig_state = agy.STATE
    orig_bin = agy.AGY_BIN
    orig_pack = coach.pack

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        log_file = tmp_path / "calls.jsonl"
        state_file = tmp_path / "state.json"
        agy_home = tmp_path / "agy_home"
        model_state = tmp_path / "model.json"
        make_fake_agy(fake_bin, log_file, state_file)

        # Put a fake credential file to make sure cleanup never deletes it.
        cred = agy_home / ".config" / "antigravity" / "credential-user-scope"
        cred.parent.mkdir(parents=True, exist_ok=True)
        cred.write_text("dummy-scope")

        # Put trap pi and codex in fake_bin so any fallback to Astra fails loudly.
        for trap in ("pi", "codex"):
            p = fake_bin / trap
            p.write_text("#!/bin/sh\necho SHOULD_NOT_CALL >&2\nexit 99\n")
            p.chmod(0o755)

        try:
            os.environ["PATH"] = f"{fake_bin}:{orig_path}"
            agy.HOME = agy_home
            agy.STATE = model_state
            agy.AGY_BIN = "agy"
            agy._auth_cache.update(at=0.0, ok=False)
            agy._usage_cache.update(at=0.0, data=None)

            app = Starlette(routes=[])
            app.router.routes.insert(0, Route("/personal/{op}", coach.dashboard, methods=["GET", "POST"]))
            agy.install(app)

            # 1. Guest mode (AGY unset): endpoints 404, provider always astra even if model.json says gemini.
            os.environ.pop("AGY", None)
            model_state.write_text(json.dumps({"provider": "gemini"}))
            assert agy.provider() == "astra" and not agy.use_gemini()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                assert (await c.get("/personal/model")).status_code == 404
                assert (await c.post("/personal/model", headers={"x-coach": "1"}, json={"provider": "gemini"})).status_code == 404
                assert (await c.get("/personal/model/limits")).status_code == 404

            # 2. Owner mode (AGY=1): switcher auth checks, persistence, and usage caching.
            os.environ["AGY"] = "1"
            model_state.unlink(missing_ok=True)
            state_file.write_text(json.dumps({"signed_in": False}))
            assert agy.provider() == "astra"

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                r = await c.get("/personal/model")
                assert r.status_code == 200
                body = r.json()
                assert body["provider"] == "astra" and body["signed_in"] is False and "agy login --no-browser" in body["login_command"]

                # Missing x-coach header -> 403.
                assert (await c.post("/personal/model", json={"provider": "gemini"})).status_code == 403
                # Invalid provider -> 400.
                assert (await c.post("/personal/model", headers={"x-coach": "1"}, json={"provider": "other"})).status_code == 400
                # Not signed in -> 409.
                r = await c.post("/personal/model", headers={"x-coach": "1"}, json={"provider": "gemini"})
                assert r.status_code == 409 and "Gemini" in r.json()["error"]
                assert agy.provider() == "astra"

                # Sign in and switch to Gemini.
                state_file.write_text(json.dumps({"signed_in": True}))
                r = await c.post("/personal/model", headers={"x-coach": "1"}, json={"provider": "gemini"})
                assert r.status_code == 200 and r.json()["provider"] == "gemini" and r.json()["signed_in"] is True
                assert agy.use_gemini() and chat.ready()

                # Usage endpoint returns mapped windows and caches 60s.
                u1 = await c.get("/personal/model/limits")
                first = u1.json()
                assert u1.status_code == 200 and first.pop("at") > 0 and first == mapped
                u2 = await c.get("/personal/model/limits")
                assert u2.status_code == 200 and json.loads(state_file.read_text())["usage_calls"] == 1

                # Usage failure returns 503.
                agy._usage_cache.update(at=0.0, data=None)
                state_file.write_text(json.dumps({"signed_in": True, "usage_fail": True}))
                u3 = await c.get("/personal/model/limits")
                assert u3.status_code == 503 and "Gemini" in u3.json()["error"]

            # 3. Verify all 5 call paths when Gemini is active (argv, settings, cleanup, no fallback).
            state_file.write_text(json.dumps({"signed_in": True}))

            # 3a. Background question: chat.ask
            ans = chat.ask("Фоновый вопрос")
            assert "Ответ от Gemini" in ans
            recs = [json.loads(line) for line in log_file.read_text().splitlines()]
            cfg = parse_settings(recs[-1])
            assert "read_file(*)" in cfg["permissions"]["deny"]
            assert "mcp(*)" in cfg["permissions"]["deny"]
            assert cfg["permissions"]["allow"] == []

            # 3b. Screenshot reading: chat.once
            seen = await chat.once("Опиши скрин", [("png", b"\x89PNG\r\n\x1a\nfake")])
            assert "Ответ от Gemini" in seen
            recs = [json.loads(line) for line in log_file.read_text().splitlines()]
            rec = recs[-1]
            cfg = parse_settings(rec)
            assert f"read_file({rec['cwd']})" in cfg["permissions"]["allow"]
            assert "read_file(*)" not in cfg["permissions"]["deny"]
            for p in ("/data", "/codex", "/app", "/proc", "/etc", "/home", "/root", "/run", "/var", "/activity"):
                assert f"read_file({p})" in cfg["permissions"]["deny"], (p, cfg["permissions"]["deny"])
            assert f"read_file({agy_home}/.gemini/antigravity-cli/antigravity-oauth-token)" in cfg["permissions"]["deny"]
            # A ban on the whole HOME would hide the tool descriptions agy keeps there.
            assert f"read_file({agy_home})" not in cfg["permissions"]["deny"]
            assert "mcp(*)" in cfg["permissions"]["deny"]
            assert "screenshot0.png" in rec["files"] and "screenshot0.png" in rec["stdin"]

            # 3c. Live chat: chat.answer with tools=dota.TOOLS (fact tools only, request_parse & replay tools denied).
            q = asyncio.Queue()
            await chat.answer("testlive", "что купить?", "что купить?", q, facts=lambda: "ФАКТЫ", tools=dota.TOOLS)
            events = []
            while not q.empty():
                events.append(q.get_nowait())
            assert any(e and e.get("tool") == "hero_info" for e in events), events
            assert any(e and e.get("text", "").startswith("Ответ от Gemini") for e in events), events
            recs = [json.loads(line) for line in log_file.read_text().splitlines()]
            cfg = parse_settings(recs[-1])
            assert "read_file(*)" not in cfg["permissions"]["deny"] and "read_file(/data)" in cfg["permissions"]["deny"]
            assert set(cfg["permissions"]["allow"]) == {f"mcp(dota/{t})" for t in dota.TOOLS} | {f"read_file({agy_home}/.gemini/antigravity-cli/mcp)"}
            for blocked in ("request_parse", "replay_window", "turning_points", "analyze_match", "inspect_fight"):
                assert f"mcp(dota/{blocked})" in cfg["permissions"]["deny"]
            (chat.DATA / "testlive.chat").unlink(missing_ok=True)

            # 3d. Match chat: chat.answer with default tools (all 9 read tools allowed, request_parse denied).
            q = asyncio.Queue()
            await chat.answer("testmatch", "где ошибка?", "где ошибка?", q, facts=lambda: "МАТЧ")
            recs = [json.loads(line) for line in log_file.read_text().splitlines()]
            cfg = parse_settings(recs[-1])
            assert set(cfg["permissions"]["allow"]) == {f"mcp(dota/{t})" for t in agy.MATCH_TOOLS} | {f"read_file({agy_home}/.gemini/antigravity-cli/mcp)"}
            assert "mcp(dota/request_parse)" in cfg["permissions"]["deny"]
            assert "mcp(dota/request_parse)" not in cfg["permissions"]["allow"]
            (chat.DATA / "testmatch.chat").unlink(missing_ok=True)

            # 3e. Post-match review: coach.analyze uses agy (not codex) and saves .ai.
            coach.pack = lambda key: {"match": 1, "hero": "Axe"}
            coach.analyze("999001-0")
            ai_file = coach.DATA / "999001-0.ai"
            ai_data = json.loads(ai_file.read_text())
            assert ai_data["state"] == "ready" and "Ответ от Gemini" in ai_data["text"], ai_data
            recs = [json.loads(line) for line in log_file.read_text().splitlines()]
            cfg = parse_settings(recs[-1])
            # The review needs no tools at all, as its instructions say.
            assert "read_file(*)" in cfg["permissions"]["deny"] and "mcp(*)" in cfg["permissions"]["deny"]
            ai_file.unlink(missing_ok=True)

            # 4. Cleanup removed per-conversation artifacts while preserving credentials and mcp_config.json.
            assert cred.exists(), "credentials must be preserved"
            mcp_cfg = json.loads((agy_home / ".gemini" / "config" / "mcp_config.json").read_text())
            assert mcp_cfg["mcpServers"]["dota"]["serverUrl"] == "http://127.0.0.1:8765/mcp"
            assert not (agy_home / ".gemini" / "antigravity-cli" / "conversations" / "conv-test-12345678.pb").exists()
            assert not (agy_home / ".gemini" / "antigravity-cli" / "brain" / "conv-test-12345678").exists()
            assert not (agy_home / ".gemini" / "state" / "sessions" / "conv-test-12345678.pb").exists()

            # 5. Gemini failures produce Gemini-specific errors and NEVER fall back to pi/codex.
            state_file.write_text(json.dumps({"signed_in": True, "fail_mode": "error_event"}))
            q = asyncio.Queue()
            await chat.answer("testfail", "вопрос", "вопрос", q, facts=lambda: "МАТЧ")
            errs = []
            while not q.empty():
                ev = q.get_nowait()
                if ev and ev.get("error"):
                    errs.append(ev["error"])
            assert errs and "Gemini" in errs[0], errs

            # ChatGPT out of its window: the same question goes to Gemini at once, and the choice stays ChatGPT.
            (fake_bin / "pi").write_text(
                "#!/bin/sh\ncat >/dev/null\necho '{\"type\":\"turn_end\",\"message\":{\"stopReason\":\"error\","
                "\"errorMessage\":\"Codex error: The usage limit has been reached\"}}'\n"
            )
            state_file.write_text(json.dumps({"signed_in": True}))
            model_state.write_text(json.dumps({"provider": "astra"}))
            agy._auth_cache.update(at=0.0, ok=False)
            coach.read_limits, real_limits = lambda: {"windows": [{"used": 100, "resetsAt": time.time() + 600}]}, coach.read_limits
            q = asyncio.Queue()
            await chat.answer("testspent", "что купить?", "что купить?", q, facts=lambda: "ФАКТЫ")
            events = []
            while not q.empty():
                events.append(q.get_nowait())
            assert any(e and e.get("text", "").startswith("Ответ от Gemini") for e in events), events
            assert not any(e and e.get("error") for e in events), events
            assert agy.provider() == "gemini" and 500 < agy.spent["until"] - time.time() <= 600
            agy.spent["until"] = time.time() - 1
            assert agy.provider() == "astra", "back by itself after the reset"
            assert not agy.ran_out("pi: connection refused") and agy.provider() == "astra"
            coach.read_limits = real_limits
            (chat.DATA / "testspent.chat").unlink(missing_ok=True)
            model_state.write_text(json.dumps({"provider": "gemini"}))
            agy.spent["until"] = 0.0

            state_file.write_text(json.dumps({"signed_in": True, "fail_mode": "exit"}))
            coach.analyze("999002-0")
            ai_fail = coach.DATA / "999002-0.ai"
            ai_err = json.loads(ai_fail.read_text())
            assert ai_err["state"] == "error" and "Gemini" in ai_err["text"], ai_err
            ai_fail.unlink(missing_ok=True)

            # Signed out while Gemini selected -> ready() is False and error names Gemini.
            state_file.write_text(json.dumps({"signed_in": False}))
            agy._auth_cache.update(at=0.0, ok=False)
            assert chat.ready() is False
            assert "Gemini" in chat.not_ready_error()
        finally:
            os.environ["PATH"] = orig_path
            if orig_env_agy is None:
                os.environ.pop("AGY", None)
            else:
                os.environ["AGY"] = orig_env_agy
            agy.HOME = orig_home
            agy.STATE = orig_state
            agy.AGY_BIN = orig_bin
            agy._auth_cache.update(at=0.0, ok=False)
            agy._usage_cache.update(at=0.0, data=None)
            coach.pack = orig_pack


asyncio.run(main())
print("OK: agy")
