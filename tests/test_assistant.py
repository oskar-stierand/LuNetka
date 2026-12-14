"""AI assistant: settings, tools, the tool loop and the streaming endpoint.
The Anthropic client is always a fake here: no test calls the real API."""
import asyncio
import json
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from backend import assistant
from backend.main import create_app
from backend.store import Store

from .test_admin_api import H, setup_admin
from .test_config import minimal


# ------------------------------------------------------------------ fake client
def text(t):
    return NS(type="text", text=t)


def tool(name, tid="t1", **inp):
    return NS(type="tool_use", id=tid, name=name, input=inp)


def reply(*content, stop="end_turn", usage=None):
    u = NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=50, cache_creation_input_tokens=0,
           **(usage or {}))
    return NS(content=list(content), stop_reason=stop, usage=u)


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def __aiter__(self):
        async def gen():
            for b in self.msg.content:
                if b.type == "text":
                    yield NS(type="text", text=b.text)
        return gen()

    async def get_final_message(self):
        return self.msg


class FakeClient:
    """Plays back the scripted replies; records every request (a snapshot of `messages`)."""

    def __init__(self, replies, error=None):
        self.replies = list(replies)
        self.error = error
        self.calls = []
        self.messages = NS(stream=self._stream)
        self.beta = NS(messages=NS(stream=self._beta_stream))
        self.models = NS(retrieve=self._retrieve)

    def _stream(self, **kw):
        if self.error:
            raise self.error
        self.calls.append({**kw, "messages": [dict(m) for m in kw["messages"]], "beta": False})
        return FakeStream(self.replies.pop(0))

    def _beta_stream(self, **kw):
        s = self._stream(**{k: v for k, v in kw.items() if k not in ("betas", "fallbacks")})
        self.calls[-1].update(beta=True, betas=kw.get("betas"), fallbacks=kw.get("fallbacks"))
        return s

    async def _retrieve(self, model):
        if self.error:
            raise self.error
        return NS(id=model)


def status_error(cls, code):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(code, request=req), body=None)


class FakeRuntime:
    def __init__(self, cfg_data=None):
        from backend.schema import parse_config
        self.loaded = NS(config=parse_config(cfg_data or minimal()))
        self.status = {"router": {"state": "online", "reason": "reachable", "latency_ms": 2.0},
                       "nas": {"state": "down", "reason": "unreachable"}}
        self.last_poll = 1000.0
        self.tailscale = NS(available=False, error=("tailscale_cli_missing", {}), devices=[], peers={},
                            refresh=self._refresh)

    async def _refresh(self):
        pass


def make_ai(replies=(), settings=None, error=None, runtime=None, pings=None):
    client = FakeClient(replies, error)
    s = settings or assistant.Settings(enabled=True, model="claude-haiku-5-5", api_key="sk-test")
    pinged = pings if pings is not None else []

    async def ping(host, timeout):
        pinged.append(host)
        return True, 1.5

    ai = assistant.Assistant(runtime or FakeRuntime(), lambda: s, client_factory=lambda key: client, ping=ping)
    return ai, client


def run(ai, *args, **kw):
    async def go():
        return [ev async for ev in ai.chat(*args, **kw)]
    return asyncio.run(go())


# ------------------------------------------------------------------ the loop
def test_off_until_enabled_and_key_set():
    for s in (assistant.Settings(enabled=False, api_key="k"), assistant.Settings(enabled=True, api_key=None)):
        ai, client = make_ai(settings=s)
        assert run(ai, "hi") == [{"type": "error", "reason": "assistant_off", "params": {}}]
        assert client.calls == []


def test_simple_answer_streams_text_and_usage():
    ai, client = make_ai([reply(text("Hello"), text(" there"))])
    ev = run(ai, "hi", language="cs")
    assert ev[0]["type"] == "conversation" and ev[0]["model"] == "claude-haiku-5-5"
    assert [e["text"] for e in ev if e["type"] == "text"] == ["Hello", " there"]
    done = ev[-1]
    assert done["type"] == "done" and done["usage"]["input_tokens"] == 100
    assert done["usage"]["cost_usd"] == assistant.cost_usd("claude-haiku-5-5", done["usage"])
    call = client.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["beta"] is False
    assert call["cache_control"] == {"type": "ephemeral"}
    assert all(t["eager_input_streaming"] for t in call["tools"])
    # the config snapshot is a cached prefix, the answer language is in it
    assert call["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "Answer in Czech" in call["system"][-1]["text"] and '"nas"' in call["system"][-1]["text"]


def test_tool_loop_runs_tools_and_keeps_history_append_only():
    ai, client = make_ai([
        reply(tool("get_status", node="nas"), stop="tool_use"),
        reply(text("NAS is down.")),
        reply(text("Still down.")),
    ])
    ev = run(ai, "Why is the NAS down?", node="nas")
    assert {"type": "tool", "name": "get_status", "node": "nas"} in ev
    assert ev[-1]["type"] == "done" and ev[-1]["usage"]["input_tokens"] == 200
    second = client.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    # the device context is a separate block, JSON-encoded, before the question
    assert '"id": "nas"' in second[0]["content"][0]["text"]
    result = second[2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t1" and not result["is_error"]
    assert json.loads(result["content"])["status"]["nas"]["state"] == "down"
    # next turn: the earlier messages are sent unchanged, new ones appended
    cid = ev[0]["id"]
    run(ai, "And now?", conversation=cid)
    third = client.calls[2]["messages"]
    assert third[:3] == second
    assert third[3]["role"] == "assistant" and third[4]["role"] == "user"
    assert client.calls[2]["system"] == client.calls[0]["system"]


def test_language_change_is_a_system_message_not_a_new_prompt():
    ai, client = make_ai([reply(text("a")), reply(text("b"))])
    cid = run(ai, "hi", language="en")[0]["id"]
    run(ai, "ahoj", conversation=cid, language="cs")
    msgs = client.calls[1]["messages"]
    assert msgs[-1] == {"role": "system", "content": "From now on answer in Czech."}
    assert client.calls[1]["system"] == client.calls[0]["system"]


def test_ping_only_config_devices():
    pinged = []
    ai, _ = make_ai(pings=pinged)
    out, err = asyncio.run(ai.run_tool("ping", {"node": "nas"}))
    assert not err and out == {"node": "nas", "host": "192.168.1.10", "reachable": True, "latency_ms": 1.5}
    out, err = asyncio.run(ai.run_tool("ping", {"node": "8.8.8.8"}))
    assert err and pinged == ["192.168.1.10"]
    out, err = asyncio.run(ai.run_tool("ping", {"node": "net"}))  # no address
    assert err


def test_tool_input_is_validated():
    ai, _ = make_ai()
    out, err = asyncio.run(ai.run_tool("ping", "garbage"))
    assert err and "INVALID_JSON" in out
    out, err = asyncio.run(ai.run_tool("get_status", {"node": "nope"}))
    assert err
    out, err = asyncio.run(ai.run_tool("rm_rf", {}))
    assert err
    out, err = asyncio.run(ai.run_tool("get_config", {}))
    assert not err and out["config"]["nodes"][2]["id"] == "nas"
    out, err = asyncio.run(ai.run_tool("get_tailscale_peers", {}))
    assert out == {"available": False, "reason": "tailscale_cli_missing", "params": {}}


def test_tailscale_peers_direct_or_relay():
    rt = FakeRuntime()
    dev_self = {"name": "mac", "dns": "mac.ts.net", "ips": ["100.1.1.1"], "os": "macOS", "online": True, "self": True}
    dev = {"name": "nas", "dns": "nas.ts.net", "ips": ["100.1.1.2"], "os": "linux", "online": True, "self": False}
    rt.tailscale = NS(available=True, error=None, devices=[dev_self, dev],
                      peers={"nas.ts.net": {"direct": False, "relay": "fra"}}, refresh=rt._refresh)
    ai, _ = make_ai(runtime=rt)
    out, _ = asyncio.run(ai.run_tool("get_tailscale_peers", {}))
    assert out["devices"][1]["direct"] is False and out["devices"][1]["relay"] == "fra"
    assert "direct" not in out["devices"][0]


def test_refusal_truncation_and_round_limit():
    ai, _ = make_ai([reply(text("no"), stop="refusal")])
    assert run(ai, "x")[-1]["reason"] == "assistant_refused"
    ai, _ = make_ai([reply(tool("ping", node="nas"), stop="max_tokens")])
    ev = run(ai, "x")
    assert ev[-1]["reason"] == "assistant_truncated" and not any(e["type"] == "tool" for e in ev)
    ai, _ = make_ai([reply(tool("get_config"), stop="tool_use")] * assistant.MAX_TOOL_ROUNDS)
    assert run(ai, "x")[-1]["reason"] == "assistant_limit"


def test_api_errors_become_codes():
    for exc, code in ((status_error(anthropic.AuthenticationError, 401), "assistant_auth"),
                      (status_error(anthropic.RateLimitError, 429), "assistant_rate_limit"),
                      (status_error(anthropic.InternalServerError, 500), "assistant_unavailable"),
                      (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")),
                       "assistant_unreachable")):
        ai, _ = make_ai(error=exc)
        assert run(ai, "x")[-1]["reason"] == code


def test_expired_conversation_and_bad_message():
    ai, _ = make_ai()
    assert run(ai, "x", conversation="gone")[-1]["reason"] == "assistant_expired"
    assert run(ai, "   ")[-1]["reason"] == "assistant_bad_message"
    assert run(ai, "x" * (assistant.MAX_MESSAGE_CHARS + 1))[-1]["reason"] == "assistant_bad_message"


def test_sonnet_and_opus_use_server_side_fallback_haiku_does_not():
    s = assistant.Settings(enabled=True, model="claude-opus-5-5", api_key="k")
    ai, client = make_ai([reply(text("ok"))], settings=s)
    run(ai, "x")
    assert client.calls[0]["beta"] and client.calls[0]["fallbacks"] == "default"
    assert client.calls[0]["betas"] == [assistant.FALLBACK_BETA]


def test_conversations_are_capped():
    ai, _ = make_ai([reply(text("ok"))] * (assistant.MAX_CONVERSATIONS + 3))
    for _ in range(assistant.MAX_CONVERSATIONS + 3):
        run(ai, "x")
    assert len(ai.conversations) <= assistant.MAX_CONVERSATIONS


def test_test_key_uses_models_endpoint():
    ai, _ = make_ai()
    assert asyncio.run(ai.test_key("k", "claude-haiku-5-5"))["reason"] == "integration_ok"
    ai, _ = make_ai(error=status_error(anthropic.AuthenticationError, 401))
    assert asyncio.run(ai.test_key("k", "claude-haiku-5-5"))["reason"] == "integration_unauthorized"
    assert asyncio.run(ai.test_key(None, "claude-haiku-5-5"))["reason"] == "integration_not_configured"


# ------------------------------------------------------------------ the API
def make_app(tmp_path, client):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(minimal()))
    return TestClient(create_app(Store(tmp_path), start_polling=False, assistant_client=lambda key: client))


def test_secrets_roundtrip_never_returns_the_key(tmp_path):
    client = FakeClient([reply(text("Hi"))])
    with make_app(tmp_path, client) as c:
        setup_admin(c)
        s = c.get("/api/admin/secrets").json()["assistant"]
        assert s == {"enabled": False, "api_key_set": False, "model": "claude-haiku-5-5",
                     "models": list(assistant.MODELS)}
        assert c.get("/api/auth").json()["assistant"] is False
        r = c.put("/api/admin/secrets", json={"assistant": {"api_key": "sk-ant-secret", "enabled": True}}, headers=H)
        assert r.json()["assistant"]["api_key_set"] is True and "sk-ant-secret" not in r.text
        assert c.get("/api/auth").json()["assistant"] is True
        assert c.put("/api/admin/secrets", json={"assistant": {"model": "gpt-5"}}, headers=H).status_code == 400
        c.put("/api/admin/secrets", json={"assistant": {"model": "claude-sonnet-5-5"}}, headers=H)
        saved = yaml.safe_load((tmp_path / "secrets.yaml").read_text())["assistant"]
        assert saved == {"enabled": True, "model": "claude-sonnet-5-5", "api_key": "sk-ant-secret"}
        assert "assistant" not in (tmp_path / "config.yaml").read_text()
        # switching off keeps the key
        c.put("/api/admin/secrets", json={"assistant": {"enabled": False}}, headers=H)
        assert c.get("/api/admin/secrets").json()["assistant"]["api_key_set"] is True
        assert c.get("/api/auth").json()["assistant"] is False


def test_chat_endpoint_streams_ndjson(tmp_path):
    client = FakeClient([reply(text("Hi"))])
    with make_app(tmp_path, client) as c:
        body = {"message": "hello", "language": "en"}
        assert c.post("/api/admin/assistant/chat", json=body, headers=H).status_code == 401
        setup_admin(c)
        assert c.post("/api/admin/assistant/chat", json=body).status_code == 403  # CSRF header
        r = c.post("/api/admin/assistant/chat", json=body, headers=H)
        assert r.headers["content-type"].startswith("application/x-ndjson")
        assert [json.loads(x) for x in r.text.splitlines()] == [{"type": "error", "reason": "assistant_off",
                                                                "params": {}}]
        c.put("/api/admin/secrets", json={"assistant": {"api_key": "k", "enabled": True}}, headers=H)
        ev = [json.loads(x) for x in c.post("/api/admin/assistant/chat", json=body, headers=H).text.splitlines()]
        assert ev[0]["type"] == "conversation" and ev[1] == {"type": "text", "text": "Hi"} and ev[-1]["type"] == "done"


def test_integration_test_button_for_the_key(tmp_path):
    client = FakeClient([])
    with make_app(tmp_path, client) as c:
        setup_admin(c)
        r = c.post("/api/admin/integrations/test", json={"integration": "assistant", "token": "k"}, headers=H)
        assert r.json()["reason"] == "integration_ok"
